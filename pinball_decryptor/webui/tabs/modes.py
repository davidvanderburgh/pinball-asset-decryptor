"""Modes tab - make a game mode of your own, as part of the card project (item 127).

The web port of ``gui/modes_tab.py`` (``ModesPanel``) in the audit's re-hang design: one
list of both kinds (modes made in the form, and modes written in C with a [C] pill), a
five-page editor (Mode | Show | Lights | Sounds | Scoring) holding every control the Tk
tab's sixteen boxes had, a code mode's Code and Assets panes, the game's own modes in a
dialog, the film cutter as a dialog, and a pinned Try it footer ("Try it on" is the
Emulate tab's own card box, ``emulate_card_var``).

WHAT A MODE IS HERE. A folder in the project, ``<project>/modes/<name>/``, holding
``mode.json`` and the mode's own art, clip and sound (:mod:`..plugins.stern.mode_project`).

HOW IT SAVES. Exactly as the Tk tab: every change saves itself half a second after the
person stops typing, to the PROJECT the mode was opened from, and only an EDIT is saved
(opening a mode on another title's card retargets it in the form, never on disk, until the
person edits it; item 148).

The form is ``self.f``: the Tk tab's ``self.v`` variables by the same keys, as plain values
mirrored at ``modes.form`` in the store. The page edits ``modes.f:<key>`` (``ui.set``), a
ticked shot ``shot:<name>``, a shot's own points ``award:<name>``. Everything the tab
decides (open, collect, the retarget words, the greying per title, the stock table, Try it)
is the Tk tab's code, ported; every rule a mode obeys is the plugins' (mode_project,
mode_tryit, code_modes, stock_modes, film_cut), called as the Tk tab called them.
"""

import json
import os
import re
import shutil
import tempfile
import threading

from ...plugins.stern import block_modes as BM   # PAD-232
from ...plugins.stern import insert_colours as IC   # PAD-668
from ...plugins.stern import mode_assets as MA
from ...plugins.stern import mode_project as MP
from ...plugins.stern import mode_tryit as MT
from ...plugins.stern import spike3 as S3   # PAD-1269: tell a Spike 3 card apart
from ...plugins.stern import spike2_spk as SPK2   # PAD-1644: a game code download
from ...core.one_look import one_look
from .. import compat
from .. import modes_filmcut as FCD
from ..modes_reading import TitleReadMixin
from ..modes_stock_remap import StockRemapMixin
from ..modes_stock_rewrite import StockRewriteMixin   # item 161
from ..modes_check import GameCheckMixin
from ..modes_order import ModesOrderMixin
from ..modes_sheet import RulesSheetMixin     # PAD-664
from ..modes_how import HowItWorksMixin       # PAD-1064
from ..modes_tryit import TryItMixin
from ..modes_blockwatch import BlockWatchMixin   # PAD-2338
from ..modes_liveblocks import LiveBlocksMixin   # PAD-2704
from ..modes_livechange import LiveChangeMixin   # PAD-2746
from ..modes_myblocks import MyBlocksMixin   # PAD-2711
from ..modes_bot import BotMixin   # PAD-2554
from ..modes_balance import BalanceMixin   # PAD-2665
from ..mode_writer_ui import ModeWriterMixin   # PAD-2607: a Blocks mode from a sentence
from .. import modes_s3_layout as S3L
from ..modes_s3_layout import S3LayoutMixin   # PAD-2507: a Spike 3 mode's screen laid out
from ..modes_jjp import JjpModesMixin         # PAD-1350: the tab on a JJP game
from ..modes_spooky import SpookyModesMixin   # PAD-1417: the tab on a Spooky game
from ..caption_timer import CaptionTimerMixin   # PAD-2578: Check the words' screen, shared with the title tab
from ..modes_pb import PbModesMixin   # PAD-2032: the tab on a Pinball Brothers game
from ..modes_bof import BofModesMixin   # PAD-2156: the tab on a Barrels of Fun game
from ..modes_proc import ApModesMixin, CgModesMixin, PgModesMixin, DpModesMixin, S1ModesMixin   # PAD-2155: American Pinball, Dutch Pinball; PAD-2162: Spike 1
from ..modes_share import _safe_name
from .base import TabService, rpc
from ...core import mode_groups as MG   # PAD-2264
from ...core import mode_notes as MN
from ...core import name_order as NO   # PAD-2265
from ...core import pad_temp
from ...core.hidden_data import bring_in as _bring_in

SAVE_DELAY_MS = 500

#: the form's fields (the Tk tab's ``self.v`` keys) and their kind
_BOOL_FIELDS = ("screen", "countdown", "lights", "advanced", "stack", "light_shots_on", "multiball",
                "start_save",                                                      # PAD-225
                "magnet", "scoop", "coil_on_0", "coil_on_1", "coil_on_2",          # PAD-381
                "coil_wait_0", "coil_wait_1", "coil_wait_2",                       # PAD-621
                "shield",                                                          # PAD-392
                "shake_on_start", "shake_on_shot", "shake_on_end",                 # PAD-414
                "toy_on_start", "toy_on_shot",                                     # PAD-2074
                "online_on_start", "online_on_shot", "online_on_won", "online_on_end",   # PAD-1479
                "seq_reset_any",                                                   # PAD-314
                "layer", "layer_pause", "layer_shots")                             # PAD-1401
_STR_FIELDS = (
    "name", "start_shot", "start_count", "seconds", "award", "screen_title", "panel_color",
    "title_color", "clip", "clip_title", "clip_when", "light_color", "light_on_raw",
    "light_off_raw", "clip_seconds", "art_mode", "end_mode", "start_sound_mode",
    "shot_sound_mode", "music_mode", "sound_shot_every", "starts_policy", "starts_count",
    "cooldown", "light_shots_color", "light_shots_pattern", "priority", "starts_kind",
    "start_event", "ends_kind", "end_event", "award_ladder", "end_shot", "clip_both",
    "clip_both_title", "clip_both_seconds", "restore_after",
    "callout_secs_0", "callout_id_0", "callout_secs_1", "callout_id_1",
    "callout_secs_2", "callout_id_2", "callout_secs_3", "callout_id_3",
    "balls", "ball_save", "add_ball_shot", "add_ball_max", "mb_on_shot",       # item 167, PAD-228
    "also_shot_0", "also_count_0", "also_shot_1", "also_count_1", "after_mode", "after_when",  # PAD-227
    "start_or_0", "start_or_1",                                                       # PAD-518
    "start_save_s",  # PAD-225
    "magnet_s", "scoop_s",   # PAD-381
    "coil_s_0", "coil_s_1", "coil_s_2", "coil_when_0", "coil_when_1", "coil_when_2",   # PAD-381
    "seq_shot_0", "seq_shot_1", "seq_shot_2", "seq_shot_3",                           # PAD-314
    "seq_shot_4", "seq_shot_5", "seq_shot_6", "seq_shot_7",
    "game_modes",                                                                     # PAD-363
    "layer_priority", "inside",                                                       # PAD-1401
    "shake_what_start", "shake_what_shot", "shake_what_end",                          # PAD-414
    "shake_s_start", "shake_s_shot", "shake_s_end", "shake_shot",
    "toy_move_start", "toy_move_shot", "toy_shot",                                    # PAD-2074
    "online_count_start", "online_count_shot", "online_count_won", "online_count_end",    # PAD-1479
    "online_n_start", "online_n_shot", "online_n_won", "online_n_end", "online_shot",
    "show_start", "show_end", "show_hit",                                             # PAD-418; PAD-642
    "game_wizard", "wizard_how",                                                      # PAD-436
    "building_floor", "building_shot", "roster_slot",                                 # PAD-589
    "challenge",                                                                      # PAD-615
    "challenge_launch", "challenge_launch_s",                                         # PAD-643
    "place_mode",                                                                     # PAD-710
    "done_count",                                                                     # PAD-747
    "with_mode",                                                                      # PAD-1537
    "select_title")                                                                   # PAD-2107
_DEFAULTS = {
    "screen": True, "countdown": True, "lights": False, "advanced": False, "stack": True,
    "light_shots_on": False, "panel_color": "#000000", "title_color": "#000000",
    "light_color": "#000000", "light_shots_color": "#000000", "clip": "none",
    "clip_when": "start", "art_mode": "panel", "end_mode": "game",
    "start_sound_mode": "none", "shot_sound_mode": "none", "music_mode": "none",
    "sound_shot_every": "1", "starts_policy": "unlimited", "starts_count": "2",
    "cooldown": "0", "light_shots_pattern": "Blink", "priority": "0", "starts_kind": "shot",
    "ends_kind": "drain", "award_ladder": "rising", "end_shot": "(no shot)",
    "clip_both": "none", "clip_both_seconds": "4", "restore_after": "6",
    "multiball": False, "balls": "3", "ball_save": "10", "add_ball_shot": "(none)", "add_ball_max": "1",
    "start_save": False, "start_save_s": "10",
    "magnet": False, "magnet_s": "2",                                          # PAD-381
    "scoop": False, "scoop_s": "3",                                            # PAD-381
    "shield": False,                                                           # PAD-392
    "building_floor": "(leave it where it is)", "building_shot": "(when it starts)",   # PAD-589
    "roster_slot": "",                                                              # PAD-589
    "challenge": "",                                                                # PAD-615: by its name
    "challenge_launch": "clip", "challenge_launch_s": "4",                          # PAD-643: clip, time or player
    "place_mode": "",                                                               # PAD-710: by its name
    "done_count": "4",                                                              # PAD-747
    "with_mode": "",                                                                # PAD-1537: by its name
    "select_title": "",                                                             # PAD-2107: "" = CHOOSE A MODE
    # PAD-414: the shaker - as it starts, on a shot, as it ends; a shake of the mode's own (strength + seconds) or
    # one of the game's ("game:<name>")
    "shake_on_start": False, "shake_on_shot": False, "shake_on_end": False,
    "shake_what_start": "hard", "shake_what_shot": "game:jackpot", "shake_what_end": "soft",
    "shake_s_start": "0.5", "shake_s_shot": "0.5", "shake_s_end": "1", "shake_shot": "",
    # PAD-2074: a toy any mode may move (Pokemon's Meowth balloon) - a move as it starts, one on every hit of a shot
    "toy_on_start": False, "toy_on_shot": False, "toy_move_start": "", "toy_move_shot": "", "toy_shot": "",
    # PAD-1479: online co-op counts - as it starts, on a shot, when it is won, as it ends
    "online_on_start": False, "online_on_shot": False, "online_on_won": False, "online_on_end": False,
    "online_count_start": "", "online_count_shot": "", "online_count_won": "", "online_count_end": "",
    "online_n_start": "1", "online_n_shot": "1", "online_n_won": "1", "online_n_end": "1", "online_shot": "",
    "coil_on_0": False, "coil_on_1": False, "coil_on_2": False, "coil_s_0": "2", "coil_s_1": "2", "coil_s_2": "2",
    "coil_when_0": "(when it starts)", "coil_when_1": "(when it starts)", "coil_when_2": "(when it starts)",
    "coil_wait_0": False, "coil_wait_1": False, "coil_wait_2": False,                 # PAD-621
    "mb_on_shot": "(when it starts)",
    "also_shot_0": "(nothing else)", "also_count_0": "1", "also_shot_1": "(nothing else)",
    "also_count_1": "1", "after_mode": "(any time)", "after_when": "game",
    "start_or_0": "(no other shot)", "start_or_1": "(no other shot)",              # PAD-518
    "seq_reset_any": False,                                                        # PAD-314
    "game_modes": "block",                                                         # PAD-363; PAD-398
    "layer": False, "layer_priority": "10", "layer_pause": False, "layer_shots": False, "inside": "",   # PAD-1401
    "show_start": "(none)", "show_end": "(none)", "show_hit": "(none)",            # PAD-418; PAD-642
    "game_wizard": "(none)", "wizard_how": "light",                                # PAD-436
    **{"seq_shot_%d" % i: "(no more shots)" for i in range(8)},
}


def _blank_form():
    f = {k: "" for k in _STR_FIELDS}
    f.update({k: False for k in _BOOL_FIELDS})
    f.update(_DEFAULTS)
    return f


#: The editor's pages, in the order the page shows them (static/js/tabs/modes.js PAGES).
PAGES = (("mode", "Mode"), ("show", "Show"), ("lights", "Lights"), ("sounds", "Sounds"),
         ("scoring", "Scoring"))

#: Which editor page holds the field each of ``mode_project.validate``'s sentences is about
#: (first match wins, so the specific ones come first). A sentence none of these match (a
#: title the app does not know) names no page.
_PROBLEM_PAGES = tuple((re.compile(rx), page) for rx, page in (
    # Mode: the multiball part (item 167), before the scoring shot sentences it shares words with
    (r"(?i)multiball|to add a ball\.$|adds a ball", "mode"),
    (r"(?i)ball save", "mode"),                                                # PAD-225
    (r"(?i)magnet", "mode"),                                                   # PAD-381
    (r"(?i)scoop", "mode"),                                                    # PAD-381
    (r"(?i)shield targets", "mode"),                                           # PAD-392
    (r"(?i)the building", "mode"),                                             # PAD-589
    (r"(?i)shake", "mode"),                                                    # PAD-414
    (r"(?i)mechanism|holds \d", "mode"),                                       # PAD-381
    # Scoring: the first shot's points, the ladder, a shot's own points, the early end
    (r"^The first shot has to be worth something", "scoring"),
    (r"^The award ladder", "scoring"),
    (r"^The per-shot awards|^A per-shot award|own points", "scoring"),
    # Mode: the shot that ends it sits under Ends on since PAD-314
    (r"to end the mode\.$|^Every shot scores|^Tick a shot that ends|^The shots that end the mode", "mode"),
    # Sounds: the end sound, the mode's own sounds, the callouts, a sound cut from a film
    (r"^The (end sound|start sound|shot sound|music) file", "sounds"),
    (r"^The shot sound plays", "sounds"),
    (r"^The sound's time in the film|^A sound cut from a film", "sounds"),
    (r"(?i)callout", "sounds"),
    # Lights: the sweep's colour, the lit shots, the game's own light shows (PAD-418)
    (r"^The light color|lit shots", "lights"),
    (r"(?i)light show", "lights"),
    # Show: the screen, its colours and picture, both clips, the screen's time, priority
    (r"^The (panel|title) color|^The screen art file|^The picture's", "show"),
    (r"clip", "show"),
    (r"^The film .* is in the mode's folder", "show"),
    (r"^The screen stays up|^The display priority", "show"),
    # Mode: name, start, time, the shots that score, how often, the events
    (r"^The mode needs a name|^Pick the shot that starts|^It has to (take|run)", "mode"),
    (r"^Pick at least one shot that scores|has no shot called", "mode"),
    (r"^How often it can start|^The wait after it ends", "mode"),
    (r"^A mode (starts|ends) on|^Pick the event that|has no event ", "mode"),
    (r"other shots?\b|^A mode cannot wait for itself|starts only after|^The mode it starts after", "mode"),
    (r"in order|^Pick at least two shots", "mode"),                                # PAD-314
    (r"game's own modes|modes to hold off|mode the app can hold off", "mode"),       # PAD-363
    (r"(?i)mini-wizard", "mode"),                                                    # PAD-436
))


def problem_pages(problems):
    """The editor pages (``PAGES`` keys, in page order) that hold what ``problems`` (the
    sentences of ``mode_project.validate``) are about."""
    found = set()
    for text in problems or ():
        for rx, page in _PROBLEM_PAGES:
            if rx.search(text):
                found.add(page)
                break
    return [k for k, _l in PAGES if k in found]


def fix_chip(problems):
    """The list's mark for a mode that cannot be built: the page to open, as the design
    names it ("Show •", "Show +1 •" when another page has something too), or "to fix" when
    no page holds it."""
    pages = problem_pages(problems)
    if not pages:
        return "to fix"
    return dict(PAGES)[pages[0]] + (" •" if len(pages) == 1 else " +%d •" % (len(pages) - 1))


#: PAD-1475 reopened: the pick lists' group of the shows the reel saw light the playfield that are no mode's own
OTHER_SHOWS = "Other shows seen lighting the playfield"


def _mode_show_reading(tab, p=None):
    """PAD-1476: ``(p, show reading, card reading, n_max)`` where the card read is this title's build and it can
    play a show by its number; else None."""
    p = p if p is not None else tab._title()
    clips = tab._how
    n_max = int(getattr(p, "show_numbers", 0) or 0) if p is not None else 0
    if clips is None or not n_max:
        return None
    ver = ".".join(str(clips.version or "").split(".")[:2])     # the card's "1.16.0" is the port's 1.16
    if os.path.basename(getattr(p, "port", "") or "") != "%s-%s.port" % (clips.game, ver):
        return None
    return p, clips.show_reading, clips.reading, n_max

def _show_name(sh, reading, num):
    """PAD-1475 reopened: a show's name: the port's, else its mode's ("Disco Volante Multiball's show") where
    the show's body is one mode's own code, else ""."""
    named = sh.names.get(str(num), "")
    if named:
        return named
    cls = sh.own.get(str(num), "")
    if cls:
        label = reading.label(cls) if reading is not None else cls
        return "%s%s show" % (label, "'" if label.endswith("s") else "'s")
    return ""


class ModesTab(CaptionTimerMixin, JjpModesMixin, SpookyModesMixin, PbModesMixin, BofModesMixin, ApModesMixin, DpModesMixin, S1ModesMixin, CgModesMixin, PgModesMixin, TitleReadMixin, TryItMixin, BalanceMixin, BotMixin, ModeWriterMixin, LiveChangeMixin, BlockWatchMixin, MyBlocksMixin, LiveBlocksMixin, GameCheckMixin, StockRemapMixin, StockRewriteMixin,
               S3LayoutMixin, RulesSheetMixin, HowItWorksMixin, ModesOrderMixin, TabService):
    ns = "modes"
    key = "Modes"
    label = "Modes"
    group = "Make"
    icon = "modes"
    #: nothing of this tab is read by the run logic (app.py); the Emulate service calls
    #: :meth:`run_ended`, and the Defaults service may answer ``modes_settings_staged``.
    exports = ()

    LOG_TAG = "[modes] "

    ABOUT_TIP = (
        "Make a game mode of your own: what starts it, how long it runs, which shots "
        "score, and what the display, lights and speakers do while it runs. Modes are "
        "saved in this project and put on the card by Write, like the other tabs' "
        "changes. One runs at a time. Standard games still go to Insider "
        "Connected. When one of your modes starts, the rest of that game stays on the machine.")

    NAME_TIP = ("What the mode is called. It is the title on its screen and clip unless you "
                "give those their own.")
    AWARD_TIP = ("Points for the first scoring shot. The second pays twice this, the third "
                 "three times, and so on. The game's own scoring is used, so its playfield "
                 "multiplier applies. Advanced can change this: Award ladder Fixed pays every "
                 "shot once, and Points per shot gives a shot its own points.")
    RAW_TIP = ("Replace the color sweep with light commands of your own, in the game's own "
               "light language. Leave both empty to use the color above.")
    START_EVENT_TIP = ("Something the game itself does: a ball starting, a multiball starting, "
                       "the skill shot being made. The mode starts the moment the game does it.")
    END_EVENT_TIP = ("The mode ends when the game does this, when its time runs out, or when "
                     "the ball drains, whichever comes first.")
    SCREEN_TITLE_TIP = ("The title on the panel. Empty uses the mode's name. Under it, the "
                        "mode writes what each shot paid, and the total at the end.")
    CLIP_TITLE_TIP = ("The title card's words, over the panel color with a sweep in the title "
                      "color. Empty uses the mode's name.")
    COOLDOWN_TIP = ("0 = no wait. The wait runs from the moment the mode ends, and carries on "
                    "through the end of a ball.")
    STARTS_TIP = ("Counted for each player. Once a ball starts again on the player's next "
                  "ball; once a game, and up to N times, start again in the next game.")
    STACK_TIP = ("On: the mode starts whenever its shot is made, even during one of the "
                 "game's own battles or multiballs. Off: it waits until the game's own battle "
                 "or multiball ends, and the next start shot after that starts it.")
    LIT_TIP = ("While the mode runs, the insert in front of every shot that scores (and every "
               "shot with its own points) shows this color and pattern, over the game's own "
               "light shows; every other insert keeps doing what the game wants. They go back "
               "to the game the moment the mode ends. Blink and Pulse repeat about twice a "
               "second and every 1.6 s; Chase lights one of them at a time.")
    FILM_TIP = ("Cut this mode's clip, its sound or its screen's picture from a video file of "
                "your own (a film, an episode, anything): pick the video, a start time and a "
                "length (up to 30 seconds), and whether to keep its letterbox or fill the "
                "frame. The mode keeps only the cut (clip.mp4, end.wav, art.png), never the "
                "video.")
    STOCK_TIP = (
        "The timers and awards of the modes the game shipped with. Pick a row, type a new "
        "value and press Set. Changes are saved with this project and put on the card by "
        "Write, like the Defaults tab. A timer that is an operator setting is the same number "
        "the Defaults tab shows (a machine still on the game's default takes the new one when "
        "it boots). A "
        "number the game works out in code can't be changed here; the row says why. To rename "
        "a mode, edit its title on the Text tab.")
    SHOW_PARAMS_TIP = ("What each shot pays, a shot that ends the mode early, a clip at both "
                       "ends, callouts at chosen seconds, and how long the screen stays up.")
    SECOND_CLIP_TIP = ("A clip at the OTHER end from the one under Clip: at the end when that "
                       "one plays at the start, and the other way round.")
    CALLOUTS_TIP = ("One of the game's own callouts, by number, when that many seconds are "
                    "left. Pick names the ones measured to play on this game; the countdown "
                    "under Sound adds its own.")
    RESTORE_TIP = ("How long the mode's own screen (Screen, above) shows its total after the "
                   "mode ends. With no screen of its own this does nothing.")

    _OWN_SOUNDS = (("sound_start", "start_sound_mode", "When it starts", "start"),
                   ("sound_shot", "shot_sound_mode", "On a scoring shot", "shot"),
                   ("music", "music_mode", "Music underneath", "music"))
    _LIGHT_PATTERN_WORDS = (("solid", "Solid"), ("blink", "Blink"), ("pulse", "Pulse"),
                            ("chase", "Chase"))
    _PART_SECTIONS = ("lights", "screen", "clip", "multiball", "ball_save", "magnet", "scoop", "coils", "shield",
                      "building", "shaker", "shows", "wizard", "roster", "challenge", "place", "done", "with")
    _TWO_COLUMN_SHOTS = 18
    CHALLENGE_NEW = "A new challenge of its own"       # PAD-615 round 2: the Starts on choice that adds one
    _PROBE_TRIES = 240
    _FILM_PARTS = (("clip", "clip", "a clip"), ("still", "screen", "a picture for the screen"),
                   ("sound", "own_sound", "a sound"))
    PARAM_CALLOUT_ROWS = 4
    PARAM_NEVER = "(no shot)"                  # PAD-314: was "(only when time runs out)" under Scoring
    #: PAD-314: the end-shot list's third entry: the shots ticked below it (``endshot:<name>``)
    END_PICK = "(these shots)"
    #: item 167: the add-a-ball list's first entry
    BALL_NONE = "(none)"
    #: PAD-418: the light-show lists' first entry
    SHOW_NONE = "(none)"
    #: PAD-589: the building list's first entry: the mode leaves it where it is
    BUILDING_NONE = "(leave it where it is)"
    #: PAD-436: the mini-wizard list's first entry: a mode of its own
    WIZARD_NONE = "(none)"
    #: PAD-228: the multiball's balls come when the mode starts, not on a shot
    MB_ON_START = "(when it starts)"
    #: PAD-227: the "and also" shot lists' first entry, the "only after" list's, and the rows shown
    ALSO_NONE = "(nothing else)"
    AFTER_NONE = "(any time)"
    ALSO_ROWS = 2
    #: PAD-518: the "or" lists beside the start shot (their hits count with its own), and their first entry
    START_OR_NONE = "(no other shot)"
    #: PAD-314: the "these shots in order" lists' first entry, and the rows the form has
    SEQ_NONE = "(no more shots)"
    SEQ_ROWS = MP.SEQUENCE_MAX
    PARAM_SECOND_CLIP = (("none", "None"), ("same", "The same clip"), ("title", "A title card"),
                         ("file", "My video…"))
    #: PAD-693: an animated GIF is a clip too (ffmpeg makes it a video like any other; it plays once)
    VIDEO_TYPES = [("Videos", "*.mp4 *.mov *.m4v *.mkv *.avi *.webm *.gif"), ("All files", "*.*")]
    #: the Tk tab's ttk.Spinbox bounds (from_, to[, step]), keyed by the form field; the
    #: page draws each as a number field with arrows. ``callout_secs`` is the four callout
    #: rows' seconds. (The film dialog's length is bounded by its own ``film.max``.)
    SPINBOXES = {
        "start_count": [1, MP.START_COUNT_MAX], "seconds": [0, 300], "clip_seconds": [1, 30, "any"],   # 0: a multiball with no clock
        "sound_shot_every": [1, 20], "starts_count": [1, MP.STARTS_MAX],
        "cooldown": [0, MP.COOLDOWN_MAX], "priority": [0, 255],
        "clip_both_seconds": [1, 30, "any"], "callout_secs": [0, 300],
        "restore_after": [1, MP.RESTORE_AFTER_MAX],
        "balls": list(MP.MULTIBALL_BALLS), "ball_save": [0, MP.BALL_SAVE_MAX],   # item 167
        "add_ball_max": [1, MP.ADD_BALL_MAX],
        "start_save_s": [1, MP.BALL_SAVE_MAX],                                  # PAD-225
        "magnet_s": [MP.MAGNET_MIN_MS / 1000, MP.MAGNET_MAX_MS / 1000, "any"],  # PAD-381
        "scoop_s": [MP.SCOOP_MIN_MS / 1000, MP.SCOOP_MAX_MS / 1000, "any"],     # PAD-381
        "coil_s": [MP.COIL_MIN_MS / 1000, MP.COIL_LONGEST_MS / 1000, "any"],    # PAD-381: coil_s_0..2 (PAD-621: a
                                                                                # coil's own longest, checked per coil)
        "also_count": [1, MP.START_COUNT_MAX],                                  # PAD-227; PAD-518
        "done_count": [1, MP.DONE_EXTRA + MP.DONE_EXTRA_MAX],                   # PAD-747: checked against the ticks
        "challenge_launch_s": [1, 60],                                          # PAD-643
    }

    #: PAD-707: the battle list's "A new monster, in <battle>'s place" (modes.js MORE_PREFIX)
    MORE_PREFIX = "A new monster, in "

    def __init__(self, window):
        super().__init__(window)
        # PAD-1546: a manufacturer or project change waits for the tab to be shown
        self._unread = False
        self.f = _blank_form()
        self._shot_names = []              # the shown title's shots; none until a card says
        self._shots_on = set()
        self._end_shots = set()            # PAD-314: the ticked shots under Ends on > (these shots)
        self._block_on = set()             # PAD-363: the game's modes ticked under "hold these off" (ids)
        self._block_touched = False        # ... and whether a tick changed since the mode opened
        self._keep_on = set()              # PAD-398: the game's features ticked to keep counting (names)
        self._done_on = set()              # PAD-747: the game's modes ticked to count toward starting it (ids)
        self._shot_awards = {n: "" for n in self._shot_names}
        self._slugs = []
        self._found = {}
        self._also_beyond = []         # PAD-227: start_also rows past the ones the form shows
        self._code_list = []           # [(slug, name)] of the project's code modes
        self._slug = None              # the form mode open in the editor
        self._spec = None
        self._code_slug = None         # the code mode shown instead, or None
        self._open_project = ""
        self._loading = False
        self._dirty = False
        self._save_job = None
        self._params_raw = {}
        self._params_kept_awards = []
        self._params_kept_callouts = []
        self._clip2_file = ""
        self._retarget_note = ""
        self._retarget_saved = None
        self._retarget_refuses = True
        self._at_cap = False
        # the title (item 148): the CARD's, and none until a card says which game it is
        self._profile = None
        self._applied_key = None
        self._card_bound = False
        self._shown = None
        self._no_port = ""
        self._title_note = ""
        self._probing = set()
        self._probe_gave_up = set()
        # the page
        self._tmp = None
        self._preview_rev = 0
        self._preview_path = ""
        self._project_hooked = None
        self._card_hooked = None
        self._ticker_job = None
        self._ticker_on = False
        self._film = None              # the open film dialog's state
        self._film_seq = 0
        self._stock_rows = {}
        self._stock_build = None
        self._stock_order = []
        self._game_mode = None         # the game's own mode shown instead (its id), or None
        self._title_read = None        # the finished read of the shown card, or None
        self._title_key = None         # PAD-434: the card the shown title came from (_card_key)
        self._title_files = None       # PAD-434: what that card was read from (_title_files_sig)
        self._init_tryit()
        self._init_balance()
        self._init_bot()
        self._init_blockwatch()
        self._init_liveblocks()
        self._init_livechange()
        self._init_check()
        self._init_reading()
        self._init_sheet()
        self._init_order()
        self._init_how()
        self.set(coop_on=False, coop_locked=False, coop_note="", coop_note_kind="", coop_shown=False,   # PAD-1017
                 coop_awards_ok=False,
                 coop_style_ok=False,
                 coop_aw={"why": "", "note": "", "rows": [], "max_words": 27}, coop_awards_tip="",   # PAD-1028
                 coop_ch={"why": "", "note": "", "pick": False, "rows": [],
                          "max_name": 27, "max": 16}, coop_chars_tip="",                      # PAD-1031
                 coop_tip=self.COOP_TIP)
        self.set(recs_shown=False, recs_n=0,                                                   # PAD-1280
                 recs={"why": "", "how": "", "rows": [], "modes": [], "counts": [], "max": 12, "max_words": 27,
                       "error": "", "saved": ""})
        self.set(idle_on=False, idle_note="", idle_note_kind="", idle_shown=False,   # PAD-1022
                 idle_tip=self.IDLE_TIP,
                 ask_on=False, ask_note="", ask_note_kind="", ask_shown=False, ask_tip=self.ASK_TIP)     # PAD-2829
        self.set(wqr_on=False, wqr_note="", wqr_note_kind="", wqr_shown=False,       # PAD-1894
                 wqr_tip=self.WQR_TIP)
        self.set(hand_on=False, hand_note="", hand_note_kind="", hand_shown=False,   # PAD-1033
                 hand_levels={"why": "", "rows": []},
                 hand_tip=self.HAND_TIP,
                 diff_on=False, diff_note="", diff_note_kind="", diff_shown=False,    # PAD-2061
                 diff_levels={"why": "", "rows": []}, diff_tip=self.DIFF_TIP)
        self.set(comp_on=False, comp_note="", comp_note_kind="", comp_shown=False,   # PAD-1041
                 comp_tip=self.COMP_TIP)
        from ...plugins.stern import timed_game as _TG                               # PAD-2778
        from .playopts import TIMED_IC_NOTE
        self.set(timed_on=False, timed_note="", timed_note_kind="", timed_shown=False, timed_tip=_TG.TIP,
                 timed_minutes=_TG.START_MINUTES, timed_ic=TIMED_IC_NOTE,
                 timed_choices=list(range(_TG.MIN_MINUTES, _TG.MAX_MINUTES + 1)))
        self.set(lampc_shown=False, lampc_on=False, lampc_map={}, lampc_note="", lampc_note_kind="",         # PAD-2609
                 lampc_project="", lampc_tip=self.LAMPC_TIP)
        self.set(cvd_on=False, cvd_preset="red_green", cvd_note="", cvd_note_kind="", cvd_shown=False,   # PAD-1589
                 cvd_tip=self.CVD_TIP, cvd_presets=self._cvd_presets(),
                 spk_on=False, spk_note="", spk_note_kind="", spk_shown=False, spk_tip=self.SPK_TIP,
                 cap_on=False, cap_note="", cap_note_kind="", cap_shown=False, cap_words=False, cap_tip=self.CAP_TIP,
                 cap_look={}, cap_looks=self._cap_looks(), cap_look_own=False)   # PAD-2410
        from ...plugins.stern import mode_project as _MPk
        self.set(keeps_ic_head=_MPk.KEEPS_IC_HEAD, keeps_ic_note=_MPk.KEEPS_IC_NOTE)   # PAD-1204: their own group
        self.set(feed_on=False, feed_url="", feed_note="", feed_note_kind="", feed_shown=False, feed_modes=False, feed_no_votes="",   # PAD-1204, PAD-2101
                 feed_tip=self.FEED_TIP, feed_url_tip=self.FEED_URL_TIP, feed_placeholder="", feed_contract=None,
                 feed_live=False, feed_live_label="", feed_live_tip="", feed_live_note="",   # PAD-1575
                 feed_overlay_tip="", feed_serial=False, feed_relay_tip="",     # PAD-2575
                 feed_initials=False, feed_initials_label="", feed_initials_tip="", feed_sounds=[], feed_lights=None)     # PAD-2645
        self.set(project="", project_label="", title_text="", title_note="", no_port="",
                 profile=self._profile_payload(None), mode_shows=[], show_pick={}, rows=[], sel=None, game_rows=[],
                 mode_groups=[],                                                                  # PAD-2264
                 game_mode=None, title_origin="",
                 cap_text="", new_ok=False, ex_ok=False, dup_ok=False, del_ok=False, copy_ok=False,
                 port_ok=False, port_shown=False, port_word="", port_targets=[],                 # PAD-396
                 examples=[], blocks_examples=[], open=False, editor_on=False, form=dict(self.f),
                 shots_on=[], end_shots_on=[], awards=dict(self._shot_awards), shots_text="", status="",
                 save_state="", labels={}, files={}, starts_words="", preview=None,
                 reasons={}, dis={}, code=None, code_words="", cut_ok=False,
                 stock={"msg": "", "rows": [], "on": False, "sel": None, "note": "",
                        "value": "", "row_on": False},
                 film=None, about=self.ABOUT_TIP, n_form=0, n_code=0, n_blocks=0, ready=False,
                 fix_pages=[], spin=dict(self.SPINBOXES), sdk_doc=self.sdk_doc(), mpf_doc=self.mpf_doc(),
                 no_port_details="", ex_tip="", own_any_ok=True, write_waits=False,
                 check_offer=False, check_wanted=False, check_done=None,
                 check_tip=self.CHECK_TIP, insider_note="", sheet=None)
        self._show_starts_words()

    # ------------------------------------------------------------------
    # the project and the window
    # ------------------------------------------------------------------
    def _export(self, name):
        """A window attribute another tab EXPORTS, or None: never the window's stand-in
        (asking the window for a missing ``*_var`` would record a gap that is not ours)."""
        svc = (getattr(self.window, "_exports", None) or {}).get(name)
        return getattr(svc, name, None) if svc is not None else None

    def _project_var(self):
        return self._export("write_assets_var") or self._export("extract_output_var")

    def project(self):
        var = self._project_var()
        p = (var.get() if var is not None else "") or ""
        p = p.strip()
        return p if p and os.path.isdir(p) else ""

    def _preview_on(self):
        try:
            return bool(self.window.modes_preview_on())
        except Exception:                                   # noqa: BLE001
            return False

    def _say(self, text):
        msg = self.LOG_TAG + text
        if self._on_loop():
            self.window.append_log(msg)
        else:
            self.ctx.loop.post(self.window.append_log, msg)

    def _hook_vars(self):
        """Follow the project folder and the Emulate tab's card box, as the Tk window's
        traces did. Looked up once every tab exists (after the first manufacturer)."""
        var = self._project_var()
        if var is not None and var is not self._project_hooked:
            self._project_hooked = var
            var.trace_add("write", lambda *_a: self._on_project_changed())
        card = self._export("emulate_card_var")
        if card is not None and card is not self._card_hooked:
            self._card_hooked = card
            card.trace_add("write", lambda *_a: self._post(self._on_try_on_changed))

    def _on_try_on_changed(self):
        """The Emulate tab's card changed: the footer's verdict, and, for a project that
        names no card of its own, which game its modes are for (_title_card)."""
        self._show_emu()
        self._refresh_if_title_stale()

    def _refresh_if_title_stale(self, quick=False):
        """PAD-434: refresh when the card the modes are for is no longer the one the title
        shows. A project made bare and then given its card (Select card, Project > Save)
        keeps its PATH, so nothing else here notices, and "This project names no card"
        stayed up until a restart. ``quick`` (the ticker) first asks the files' size and
        time whether anything was written. True when it refreshed."""
        if not self.shown():               # PAD-1546: on_show asks the same
            return False
        project = self.project()
        if (project and getattr(self, "_visible", False) and self._preview_on()
                and self._title_stale(project, quick)):
            self._save_if_edited()
            self.refresh()
            self.refresh_stock_modes()
            return True
        return False

    @staticmethod
    def _card_key(card, via):
        """What a title is told apart by: the card's role, image and build."""
        if card is None:
            return None
        image = os.path.normcase(os.path.abspath(card.image)) if card.image else ""
        return via, image, card.game_dir, card.version

    def _title_files_sig(self, project):
        """The files _title_card reads (the anchor, the extract's record) by size and time,
        and the "Try it on" path. Only stats them: safe on the loop every tick."""
        from ...core import extract_source, project_file
        var = self._export("emulate_card_var")
        sig = [project or "", ((var.get() if var is not None else "") or "").strip()]
        for name in (project_file.ANCHOR_NAME, extract_source.SIDE_CAR):
            try:
                st = os.stat(os.path.join(project, name)) if project else None
            except OSError:
                st = None
            sig.append((st.st_size, st.st_mtime_ns) if st is not None else None)
        return tuple(sig)

    def _title_stale(self, project, quick=False):
        """True when _title_card answers another card than the shown title's. It reads the
        project's JSON, never an image."""
        sig = self._title_files_sig(project)
        if quick and sig == self._title_files:
            return False
        try:
            stale = self._card_key(*self._title_card(project)) != self._title_key
        except Exception:                                   # noqa: BLE001 - a check, never a failure
            return False
        if not stale:
            self._title_files = sig
        return stale

    def _post(self, fn, *args):
        if self._on_loop():
            fn(*args)
        else:
            self.ctx.loop.post(fn, *args)

    def _on_project_changed(self):
        if not self._load_now():
            return
        if self._spk_on():
            self._post(self.spk_refresh)        # the sound folder may follow the project
            return
        if self._pb_on() or self._bof_on():
            return                              # PAD-2032, PAD-2156: a PB or BoF title's modes need no project
        proc = self._proc_on()
        if proc:
            self._post(getattr(self, proc + "_refresh"))    # PAD-2155: the sound folder may follow the project
            return
        if self._jjp_on():
            self._post(self.jjp_refresh)        # the sound folder may follow the project
            return
        if not self._preview_on():
            return
        self._post(self._refresh_all)

    def _load_now(self):
        """PAD-1546: a manufacturer or project change reads the modes now only while this
        tab is the one on screen.  Behind another tab it is read when the tab is next shown
        (on_show), so opening the last project at start, about 0.4 s of reading every port
        file, does not hold up the tabs coming up."""
        if not getattr(self, "_visible", False):
            return False
        if self.shown():
            return True
        self._unread = True
        return False

    def _refresh_all(self):
        self.refresh()
        self.refresh_stock_modes()
        self.refresh_stock_remap()             # item 160: the counts-as table
        self.refresh_stock_rewrite()           # item 161: the rewrite rows
        self._emu_call("fill_card")            # PAD-2673

    # -- hooks ------------------------------------------------------------
    def rail_needs(self):
        # PAD-1350: a JJP title's modes need no project (they are the person's own folder)
        return "none" if (self._jjp_on() or self._spk_on() or self._pb_on() or self._bof_on()
                          or self._proc_on()) else None

    def _proc_on(self):
        """PAD-2155: the namespace of the American Pinball / Dutch Pinball editor this card's
        maker has (``apm`` / ``dpm``; PAD-2162: ``s1m`` for Spike 1, ``cgm`` for Chicago Gaming, ``pgm`` for Pedretti), else ""."""
        return "apm" if self._apm_on() else "dpm" if self._dpm_on() else "s1m" if self._s1m_on() else "cgm" if self._cgm_on() else "pgm" if self._pgm_on() else ""

    def on_manufacturer(self, mfr):
        self._to_manufacturer()
        self._watch_show()                      # PAD-2392: a run of the other maker is not this page's

    def _to_manufacturer(self):
        if self._bof_on():                      # PAD-2156
            self.set(jjp={"on": False}, spk={"on": False}, pb={"on": False}, apm={"on": False}, dpm={"on": False},
                     s1m={"on": False}, cgm={"on": False}, pgm={"on": False})
            if self._load_now():
                self.bof_refresh()
            return
        self.set(bof={"on": False})
        proc = self._proc_on()                  # PAD-2155
        for ns in ("apm", "dpm", "s1m", "cgm", "pgm"):
            if ns != proc:
                self.set(**{ns: {"on": False}})
        if proc:
            self.set(jjp={"on": False}, spk={"on": False}, pb={"on": False})
            if self._load_now():
                getattr(self, proc + "_refresh")()
            return
        if self._pb_on():                       # PAD-2032
            self.set(jjp={"on": False}, spk={"on": False})
            if self._load_now():
                self.pb_refresh()
            return
        self.set(pb={"on": False})
        if self._spk_on():
            self.set(jjp={"on": False})
            if self._load_now():
                self.spk_refresh()
            return
        self.set(spk={"on": False})
        if self._jjp_on():
            if self._load_now():
                self.jjp_refresh()
            return
        self.set(jjp={"on": False})
        self._hook_vars()
        if self._load_now():
            self._unread = False
            self._refresh_all()
            self._show_emu()

    @one_look()                                             # PAD-2581
    def on_show(self):
        """The tab came forward: the list, the code modes and the stock table read again
        (another tab or the person may have changed the modes folder); the open mode is
        reopened only when the project changed or it is gone, or the card the modes are for
        changed (PAD-434: a card saved into the same folder)."""
        if self._bof_on():                      # PAD-2156
            self.bof_refresh()
            return
        proc = self._proc_on()                  # PAD-2155
        if proc:
            getattr(self, proc + "_refresh")()
            return
        if self._pb_on():
            self.pb_refresh()
            return
        if self._spk_on():
            self.spk_refresh()
            return
        if self._jjp_on():
            self.jjp_refresh()
            return
        self._hook_vars()
        if self._unread:
            # PAD-1546: a manufacturer or project change came while another tab was shown
            self._unread = False
            self._save_if_edited()
            self._refresh_all()
        elif self.project() != (self.get("project") or "") or (
                self._slug is not None and not os.path.isfile(
                    os.path.join(MP.mode_folder(self._open_project, self._slug), MP.MODE_FILE))
                ) or self._title_stale(self.project()):
            self._save_if_edited()
            self.refresh()
            self.refresh_stock_modes()
        else:
            self._refresh_list()
            self.refresh_stock_modes()
        self._show_emu()
        self._emu_call("fill_card")             # PAD-2673: an empty "Try it on" takes the project's card
        self._kick_ticker()

    def on_project(self, folder):
        # PR #68 review: the window now tells every tab of a project change, and this tab's own trace on the same
        # folder (_hook_vars) already reads it - only without that trace does the window's word count
        if self._project_hooked is None:
            self._on_project_changed()

    def reread_project(self, folder):
        """The same project, changed on the disk."""
        if self._project_hooked is not None:
            self._on_project_changed()

    def on_close(self):
        self.words_cancel()
        self.caption_close()
        self._ticker_on = False
        self._bot_close()
        self._watch_stop()
        if self._save_job is not None:
            try:
                self.ctx.loop.after_cancel(self._save_job)
            except Exception:                               # noqa: BLE001
                pass
            self._save_job = None
            if self._dirty:
                try:
                    self.save_now()
                except Exception:                           # noqa: BLE001
                    pass
        if self._film is not None:
            self._film_close()
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)

    def on_field(self, key, value):
        if key.startswith("f:"):
            self._edit(key[2:], value)
        elif key.startswith("shot:"):
            self._edit_shot(key[5:], bool(value))
        elif key.startswith("endshot:"):                 # PAD-314
            self._edit_end_shot(key[8:], bool(value))
        elif key.startswith("block:"):                   # PAD-363
            self._edit_block(key[6:], bool(value))
        elif key.startswith("keep:"):                    # PAD-398
            self._edit_keep(key[5:], bool(value))
        elif key.startswith("done:"):                    # PAD-747
            self._edit_done(key[5:], bool(value))
        elif key.startswith("award:"):
            self._edit_award(key[6:], "" if value is None else str(value))
        elif key == "try_on":
            self._set_try_on(str(value or ""))
        elif key == "leave_out":
            self.set(leave_out=bool(value))
        elif key == "stock_value":
            st = dict(self.get("stock") or {})
            st["value"] = "" if value is None else str(value)
            self.set(stock=st)
        elif key.startswith("film:"):
            self._film_field(key[5:], value)
        else:
            self.set(**{key: value})

    # -- the ticker: Try it's starting -> live, and the emulator's state for the buttons
    def _kick_ticker(self):
        if self._ticker_on:
            return
        self._ticker_on = True
        self._ticker_job = self.ctx.loop.after(150, self._tick)

    def _tick(self):
        self._ticker_job = None
        shown = self.window.ctx.store.get("shell", "tab") == self.ns
        working = self._tryit["state"] in self.TRYIT_WORKING or self._check_working()
        live = self._tryit["state"] == "live"
        if not (shown or working or live):
            self._ticker_on = False
            return
        try:
            self._tryit_tick()
            self._watch_follow()
            self._check_tick()
            self._show_emu(quiet=True)
            if shown and not working:
                self._refresh_if_title_stale(quick=True)   # PAD-434: a Save while the tab is up
        except Exception:                                   # noqa: BLE001
            pass
        self._ticker_job = self.ctx.loop.after(150 if working else 1000, self._tick)

    # ------------------------------------------------------------------
    # the list
    # ------------------------------------------------------------------
    def refresh(self, select=None, select_code=None, select_game=None):
        """Re-read the project's modes into the list, keeping (or choosing) a selection."""
        project = self.project()
        if self._slug is not None and project != self._open_project:
            self._save_if_edited()
            self._slug, self._spec = None, None
        if project != (self.get("project") or ""):
            self._game_mode = None
        self.set(project=project,
                 project_label=("Saved in %s" % os.path.join(project, MP.MODES_DIRNAME))
                 if project else
                 "Open or extract a card project first (Extract tab) - modes are saved in it.")
        found, broken = MP.list_modes(project) if project else ([], [])
        for slug, err in broken:
            self._say("could not read the mode in %s: %s" % (slug, err))
        self._slugs = [s for s, _ in found]
        self._found = dict(found)
        self._code_list = [(s, n) for s, kind, n in (MT.list_all(project) if project else [])
                           if kind == "code"]
        self._refresh_code_modes(project)
        self._at_cap = bool(project) and len(found) >= MP.MAX_MODES
        self._new_ok = bool(project) and len(found) < MP.MAX_MODES
        self._ex_ok = bool(project)
        self._apply_project_title(project)
        self._refresh_port_targets(project)                 # PAD-396: after the card's title is known
        self._show_cap(project, len(found))
        self._publish_coop(project)                          # PAD-1017
        self._publish_idle(project)                          # PAD-1022
        self._publish_ask(project)                           # PAD-2829
        self._publish_wifi_qr(project)                       # PAD-1894
        self._publish_handicap(project)                      # PAD-1033
        self._publish_access(project)                        # PAD-1589
        self._publish_comp(project)                          # PAD-1041
        self._publish_timed(project)                         # PAD-2778
        self._publish_feed(project)                          # PAD-1204
        self._publish_records_count(project)                 # PAD-1280
        codes = [s for s, _n in self._code_list]
        game = self._game_ids()
        if select_game is not None and select_game in game:
            self._show_game_mode(select_game)
            return
        if (select is None and select_code is None and self._game_mode is not None
                and self._game_mode in game):
            self._show_game_mode(self._game_mode)
            return
        self._game_mode = None
        if select_code in codes:
            self._show_code(select_code)
            return
        if select is None and self._code_slug in codes:
            self._show_code(self._code_slug)
            return
        self._code_slug = None
        want = select if select in self._slugs else (
            self._slug if self._slug in self._slugs else None)
        if want is None and self._slugs:
            want = self._slugs[0]
        if want is None and codes and select is None:
            self._show_code(codes[0])
            return
        if want is None:
            self._slug, self._spec = None, None
            self._blank_form()
            self._set_editor_state(False)
            self.set(status="" if not project else self._no_modes_words(),
                     save_state="", sel=None, code=None, game_mode=None)
            self._note_no_port_in_status()
            self._publish_rows()
            return
        self._open(want, self._found[want])

    #: PAD-1017: co-op play (plugins/stern/coop_play.py), the card's game-wide option beside the modes: it runs on the
    #: mode runtime, and a co-op game stays off Insider Connected
    COOP_TIP = (
        "Lets 2 to 4 players play one game together, on a game with no co-op of its own. On the machine, hold "
        "both flipper buttons in attract to open the start menu and pick CO-OP PLAY or a TEAM PLAY game. Or hold "
        "the right flipper button and press Start to add a teammate. A team shares one score and all of the game's "
        "progress, and takes turns ball by ball. Each team size has its own high score board. On a game with "
        "characters, the start menu also asks for a style: NORMAL, CHARACTERS (a character each, no special "
        "abilities) or ENHANCED (each character's ability works). Co-op and team games, and any game played "
        "ENHANCED, stay off Insider Connected; every other game reports to it as usual. Write puts co-op on the "
        "card.")

    def _publish_coop(self, project):
        """PAD-1017: the Co-op play tick, and under it how a teammate joins, or in red why this game cannot have it.
        PAD-1062: a game that has co-op of its own (or no port to add it) greys the tick out, with why under it; an
        unread title (NO_TITLE) leaves it as it was, as Write may still find the card."""
        from ...plugins.stern import coop_play as _CP
        on = bool(project) and _CP.load(project)
        prof = _CP.project_title(project) if project else None
        why = _CP.title_refusal(prof) if project else ""
        # parity: dispatch, a Spike 3 game has its own 64-bit co-op
        a64 = getattr(prof, "arch", "arm") == "a64"                      # PAD-1326: a Spike 3 game's co-op
        locked = self._coop_locked(why) and not on
        note, kind = (why, "") if locked else ("", "")
        if on:
            if why:
                note, kind = why, "err"
            # parity: dispatch, Spike 3 co-op has its own wording
            elif a64:
                note = ("On the card: " + _CP.HOW_A64[0].upper() + _CP.HOW_A64[1:] + ". " + _CP.INSIDER_HOW + " " + _CP.A64_LEFT_OUT[0].upper() + _CP.A64_LEFT_OUT[1:] + ".")
            else:
                note = ("On the card: " + _CP.HOW[0].upper() + _CP.HOW[1:] + ". " + _CP.INSIDER_HOW
                        + ("" if not getattr(self, "_slugs", ()) and not getattr(self, "_code_list", ())
                           else " A game one of your modes starts in stays off it too."))
            # parity: dispatch, Spike 3 co-op has its own wording
            rows = _CP.alt_ticked(project) if not a64 else []
            if rows:                                    # Simon (2026-12-02): the service menu's co-op rows
                names = {"alt_avail": "Modes Available", "alt_style": "Default Style", "alt_pick": "Style Selection"}
                note += " In the service menu the operator can change: %s." % ", ".join(names[k] for k in rows)
        self.set(coop_shown=bool(project), coop_on=on, coop_locked=locked, coop_note=note,
                 coop_note_kind=kind,
                 coop_awards_ok=on and kind != "err",                     # PAD-1028 (PAD-2002: Spike 3 too)
                 coop_style_ok=on and kind != "err",                      # PAD-2002: Default Style, Spike 3 too
                 coop_awards_tip=self.COOP_AWARDS_TIP,
                 coop_chars_tip=self.COOP_CHARS_TIP,                                            # PAD-1031
                 coop_save_tip=self.COOP_SAVE_TIP, coop_load_tip=self.COOP_LOAD_TIP,            # PAD-1053
                 coop_style=_CP.load_style(project) if project else "normal",                    # PAD-1558
                 coop_style_opts=[{"value": k, "label": _CP.STYLE_LABELS[k]} for k in _CP.STYLES_DEFAULT],
                 coop_style_tip=self.COOP_STYLE_TIP,
                 # Nathan Hestley (2026-12-01): the Co-op & Teams grid and ALTERNATIVE MODES (Play options); the
                 # Modes tab's "Style picked" is gone (STYLE SELECTION is the operator's)
                 # parity: dispatch, the co-op grid is Spike 2 only, Spike 3 has its own row
                 **self._coop_grid_state(project, on and kind != "err" and not a64))
        self._coop_dots(project)

    def _coop_dots(self, project):
        """Simon (2026-12-01): the Play options pages' dots in the left column follow co-op play's switch."""
        po = self.window.service("playopts") if getattr(self, "window", None) is not None else None
        if po is not None and hasattr(po, "_subs"):
            try:
                po.set(subs=po._subs(project))
            except Exception:                           # noqa: BLE001 - the dots wait for the tab's own publish
                pass

    def _coop_grid_state(self, project, usable):
        """Nathan Hestley (2026-12-01): the Co-op & Teams page's state - the grid's cells, ALTERNATIVE MODES and its
        rows' starting values. *usable*: co-op play is on and this game can have it (else the page greys it)."""
        from ...plugins.stern import coop_play as _CP
        mask = _CP.load_grid(project) if project else _CP.GRID_STOCK
        chars = bool(project) and bool(_CP.load_characters(project).get("pick"))
        cells = []
        for g in _CP.GRID_GROUPS:
            for st in _CP.STYLES_DEFAULT:
                always = (g, st) in _CP.GRID_ALWAYS
                why = ("The game's own game: always offered." if always else
                       self.COOP_CHARS_NEEDED if st != "normal" and not chars else "")
                cells.append({"group": g, "style": st, "on": bool(mask & _CP.grid_bit(g, st)), "can": not why,
                              "why": why})
        d = _CP.alt_defaults(project) if project else {"avail": "all", "pick": "player"}
        return dict(coop_grid=cells, coop_grid_tip=self.COOP_GRID_TIP, coop_grid_usable=bool(usable),
                    coop_grid_groups=[{"key": g, "label": _CP.GRID_GROUP_LABELS[g]} for g in _CP.GRID_GROUPS],
                    coop_grid_styles=[{"key": k, "label": _CP.STYLE_LABELS[k]} for k in _CP.STYLES_DEFAULT],
                    coop_grid_stock=mask == _CP.GRID_STOCK, coop_chars=chars,
                    coop_rows=_CP.alt_ticked(project) if project else [],      # Simon (2026-12-02)
                    coop_alt_avail=d["avail"], coop_alt_pick=d["pick"],
                    coop_alt_avail_opts=[{"value": k, "label": "%d  %s" % (n, nm)} for n, (k, nm) in
                                         enumerate(zip(_CP.AVAIL_KEYS, _CP.AVAIL_NAMES))],
                    coop_alt_pick_opts=[{"value": k, "label": "%d  %s" % (n, nm)} for n, (k, nm) in
                                        enumerate(zip(_CP.PICK_KEYS, _CP.PICK_NAMES))],
                    coop_alt_help={"avail": _CP.AVAIL_HELP, "style": _CP.STYLE_ROW_HELP, "pick": _CP.PICK_HELP})

    @staticmethod
    def _coop_locked(why):
        """PAD-1062: whether :func:`coop_play.title_refusal`'s *why* greys the Co-op play tick out."""
        from ...plugins.stern import coop_play as _CP
        return bool(why) and why != _CP.NO_TITLE

    #: PAD-1028: the co-op game's awards (plugins/stern/coop_play.py "a co-op game's awards")
    COOP_AWARDS_TIP = (
        "After each co-op game the machine shows who did best at each award you tick here: most points, most ball "
        "saves, the longest ball, and any count of the game's own (on Godzilla, the jet fighters destroyed). They "
        "show in the attract mode the way the game shows its champions, in the game's own look, until the next game "
        "starts.")

    def _publish_coop_awards(self, project):
        from ...plugins.stern import coop_play as _CP
        why, rows = _CP.project_awards(project) if project else ("", [])
        on = sum(1 for a in rows if a["on"] and a["words"])
        note = ("%d of %d ticked. The card takes the first %d ticked." % (on, len(rows), _CP.MAX_AWARDS)
                if on > _CP.MAX_AWARDS else "%d ticked." % on if rows else "")
        self.set(coop_aw={"why": why, "note": note, "max_words": _CP.MAX_WORDS,
                          "rows": [{"key": a["key"], "words": a["words"], "on": bool(a["on"]), "counts": a["counts"],
                                    "stock_words": a["stock_words"], "kind": a["kind"]} for a in rows]})

    @rpc
    def coop_awards_refresh(self):
        """PAD-1028: the Co-op awards dialog's rows, read off the project's card (cached)."""
        self._publish_coop_awards(self.project())
        return True

    @rpc
    def coop_award_set(self, key, on=None, words=None):
        """PAD-1028: tick, untick or rename one co-op award."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or not key:
            return False
        rows = {a["key"]: a for a in (self.get("coop_aw") or {}).get("rows") or []}
        was = rows.get(key) or {}
        if words is not None and not _CP.clean_words(words):
            words = was.get("stock_words") or None
        _CP.save_award(project, key, on=on, words=words)
        hist = []
        if on is not None:
            hist.append(history_log.diff_scalar("modes  co-op award %s" % (was.get("words") or key),
                                                "on" if was.get("on") else "off", "on" if on else "off"))
        if words is not None:
            hist.append(history_log.diff_scalar("modes  co-op award %s words" % key, was.get("words") or "",
                                                _CP.clean_words(words)))
        history_log.record(project, [h for h in hist if h])
        self._publish_coop_awards(project)
        return True

    @rpc
    def coop_awards_defaults(self):
        """PAD-1028: every co-op award as the game's defaults again."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        _CP.save_award(project, None)
        hist = history_log.diff_scalar("modes  co-op awards", "changed", "defaults")
        history_log.record(project, [hist] if hist else [])
        self._publish_coop_awards(project)
        return True

    # ---- PAD-1280: records of the owner's own on the game's high scores (plugins/stern/mode_records.py) ----
    def _publish_records_count(self, project):
        """The High scores button under the mode list: shown for a project, with the number of its records."""
        from ...plugins.stern import mode_records as _MR
        self.set(recs_shown=bool(project), recs_n=len(_MR.load(project)) if project else 0)

    def _own_mode_choices(self):
        """The project's own modes a record can count in: ``own:<the name the runtime gives it>``, each once."""
        out, seen = [], set()
        for r in self.get("rows") or []:
            name = " ".join(str(r.get("name") or "").split())
            if name and name.upper() not in seen:
                seen.add(name.upper())
                out.append({"value": "own:" + name, "label": name})
        return out

    def _publish_records(self, project, error="", saved=""):
        from ...plugins.stern import mode_records as _MR
        why, got = _MR.project_choices(project) if project else (_MR.NO_TITLE, {"modes": [], "counts": []})
        own = self._own_mode_choices()
        names = {m["value"]: m["label"] for m in (got.get("modes") or []) + own}
        counts = {c["key"]: c["label"] for c in got.get("counts") or []}
        rows = []
        for r in _MR.load(project) if project else []:
            gone = r["mode"] and r["mode"] not in names
            rows.append(dict(r, what=_MR.describe(r, names),
                             counts_words=[counts.get(c, c) for c in r["counts"]],
                             note=("Its mode is not in this project's game any more: the record is left off the card."
                                   if gone and r["mode"].startswith("game:") else
                                   "No mode of this project is called that any more: it never counts." if gone
                                   else "")))
        note = _MR.attract_note(_MR.project_title(project)) if project else ""     # PAD-1327
        self.set(recs={"why": why, "how": _MR.HOW + (" " + note if note else ""), "rows": rows,
                       "modes": [{"value": "", "label": "The whole game"}]
                       + [dict(m, group="The game's own modes") for m in got.get("modes") or []]
                       + [dict(m, group="Your modes") for m in own],
                       "counts": got.get("counts") or [], "max": _MR.MAX_RECORDS, "max_words": _MR.MAX_WORDS,
                       "max_desc": _MR.MAX_DESC, "error": error, "saved": saved},
                 recs_shown=bool(project), recs_n=len(rows))

    @rpc
    def records_refresh(self):
        """PAD-1280: the High scores dialog's records and what this card's game offers them (read off the card,
        cached)."""
        self._publish_records(self.project())
        return True

    @rpc
    def record_save(self, key, rec):
        """PAD-1280: keep a record of the owner's (a new one when *key* is empty). False with the reason in the
        dialog's ``error`` when it cannot be kept."""
        from ...core import history_log
        from ...plugins.stern import mode_records as _MR
        project = self.project()
        if not project or not isinstance(rec, dict):
            return False
        was = next((r for r in _MR.load(project) if r["key"] == key), None) if key else None
        try:
            got = _MR.save_record(project, key or "", rec)
        except _MR.RecordError as e:
            self._publish_records(project, error=str(e))
            return False
        now = next((r for r in _MR.load(project) if r["key"] == got), None) or {}
        hist = history_log.diff_scalar("modes  high score record %s" % (now.get("name") or got),
                                       _MR.describe(was) if was else "none", _MR.describe(now) if now else "none")
        history_log.record(project, [hist] if hist else [])
        self._say("high scores: %s %s" % ("changed" if was else "added", now.get("name") or got))
        self._publish_records(project, saved=got)
        return got

    @rpc
    def record_delete(self, key):
        """PAD-1280: take a record of the owner's out of the project."""
        from ...core import history_log
        from ...plugins.stern import mode_records as _MR
        project = self.project()
        if not project or not key:
            return False
        gone = _MR.delete_record(project, key)
        if gone is not None:
            hist = history_log.diff_scalar("modes  high score record %s" % gone["name"], _MR.describe(gone), "none")
            history_log.record(project, [hist] if hist else [])
            self._say("high scores: deleted %s" % gone["name"])
        self._publish_records(project)
        return gone is not None

    #: PAD-1031: co-op characters (plugins/stern/coop_play.py "co-op characters")
    COOP_CHARS_TIP = (
        "Each teammate picks a character at the start of their first ball: the machine shows its picture, its name "
        "and what it does, the flippers move to the next one (one another teammate has is skipped), the Action button "
        "takes it, and when the time to pick runs out (the seconds count down on the machine) the one shown is taken. "
        "RANDOM picks one nobody has. Its ability holds while that teammate is up. A player alone picks one too by "
        "choosing CHARACTERS or ENHANCED for their game on the start menu.")

    def _publish_coop_chars(self, project):
        from ...plugins.stern import coop_play as _CP
        why, pw = _CP.project_powers(project) if project else ("", [])      # round 6: the powers a character is made of
        chars = _CP.load_characters(project)
        parts = {p["key"]: p for p in pw}
        wf = {k: p["words"] for k, p in parts.items() if p["cfg"]}
        prof = _CP.project_title(project) if project else None
        rows = []
        for c in chars["list"]:
            got = _CP.compose(c["powers"], parts, c["times"]) if pw else {
                "cfg": "", "line": "", "missing": list(c["powers"]), "over": []}
            shown, cut = _CP.badge_on_card(c, wf if pw else None)
            rows.append({"name": c["name"], "sub": c["sub"], "ability": c["ability"], "powers": list(c["powers"]),
                         # PAD-1367: each timed power's time, its own or the stock one
                         "times": {k: c["times"].get(k, t[1]) for k, t in _CP.TIMED.items()},
                         "header": c["header"], "words": _CP.character_words(c, wf if pw else None),
                         "badge_cut": shown if cut else "",       # PAD-1083: too long for its card: what shows
                         # PAD-1363: its own card text in place of its powers' lines ("" theirs)
                         "text": c["text"], "powers_line": got["line"], "line": c["text"] or got["line"],
                         "text_cut": _CP.text_on_card(c["text"])[0] if c["text"] and _CP.text_on_card(c["text"])[1]
                         else "",
                         "missing": got["missing"], "over": got["over"],
                         "lost": bool(c["powers"]) and not got["cfg"],
                         "picture": bool(_CP.picture_path(project, c)), "colour": c.get("colour") or "",
                         "video": bool(_CP.video_path(project, c)),                          # PAD-1079
                         # PAD-1123: what plays once it is picked
                         "picked_clip": os.path.basename(_CP.picked_clip_path(project, c)),
                         "picked_still": _CP.is_still(_CP.picked_clip_path(project, c)),
                         "picked_sound": os.path.basename(_CP.picked_sound_path(project, c))})
        lost = sum(1 for r in rows if r["lost"])
        partly = sum(1 for r in rows if r["missing"] and not r["lost"])
        note = ("%d character(s). " % len(rows) if rows else "") + (
            "%d of them ask only for powers this game has not got; they have none on the card. " % lost if lost
            else "") + ("%d of them ask for a power this game has not got; it is left off their card." % partly
                        if partly else "")
        self.set(coop_ch={"why": why, "note": note.strip(), "pick": chars["pick"], "rows": rows,
                          "time": chars["time"], "times": list(_CP.PICK_TIMES),                 # PAD-1044
                          "powers": [{"key": p["key"], "group": p["group"], "words": p["words"], "line": p["line"],
                                      "does": p["does"], "ok": bool(p["cfg"]), "why": p["why"],
                                      # PAD-1367: a timed power's drop-down
                                      "timed": [{"value": v, "label": _CP.time_label(p["key"], v)}
                                                for v in _CP.TIMED[p["key"]][2]] if p["key"] in _CP.TIMED else []}
                                     for p in pw],
                          "groups": list(_CP.POWER_GROUPS), "refused": getattr(self, "_coop_refused", ""),
                          "preview": self._coop_preview(project, chars),                        # PAD-1031
                          "look": self._coop_look(project, chars),                              # PAD-1079
                          "intro": os.path.basename(_CP.intro_path(project, chars)) if project else "",   # PAD-1114
                          # PAD-1476: the game's light show played with it, by the game's own number ("" none)
                          "intro_show": "#%d" % chars["intro_show"] if chars.get("intro_show") else "",
                          "intro_show_off": "" if prof is not None and getattr(prof, "show_numbers", 0) else (
                              "%s cannot play the game's light shows by number." % prof.label if prof is not None
                              else "No card picked yet."),
                          # PAD-1219: the awards ceremony's own video
                          "ceremony": os.path.basename(_CP.ceremony_path(project, chars)) if project else "",
                          # PAD-1317: and its own music
                          "ceremony_sound": os.path.basename(_CP.ceremony_sound_path(project, chars)) if project else "",
                          "ceremony_max": _CP.CEREMONY_SOUND_MAX_SECONDS,
                          # PAD-1611: the character select's own music
                          "select_sound": os.path.basename(_CP.select_sound_path(project, chars)) if project else "",
                          "select_max": _CP.SELECT_SOUND_MAX_SECONDS,
                          "by_mode": self._coop_by_mode(project, chars),                        # PAD-1637
                          "bonus": bool(chars.get("bonus")),                                     # PAD-1123
                          "picked_max": _CP.PICKED_MAX_SECONDS, "still_s": _CP.PICKED_STILL_SECONDS,
                          # PAD-2015: Spike 3 draws the cards over its whole display, and its videos as short loops
                          # parity: dispatch, a Spike 3 game has its own 64-bit co-op
                          "drawn": bool(prof is not None and getattr(prof, "arch", "") == "a64"),
                          "film_s": _CP.DRAWN_FILM_SECONDS,
                          "videos": "" if prof is None or _CP.can_video(prof) else (
                              "%s cannot play a video behind its pick screen yet: a character's video is kept, and "
                              "its picture shows." % prof.label),
                          "max_name": _CP.MAX_NAME, "max_sub": _CP.MAX_SUB, "max_header": _CP.MAX_HEADER, "max_text": _CP.MAX_TEXT,
                          "max": _CP.MAX_CHARACTERS})
        self._coop_refused = ""

    def _coop_look(self, project, chars):
        """PAD-1079: the pick's look for the dialog's Look section: the title, each colour as the cards draw it
        (``own``: the owner set it), the background picture and how dark it is."""
        from ...plugins.stern import coop_play as _CP
        th = _CP.theme_of(chars.get("theme"))
        own = chars.get("theme") or {}
        match = bool(th["match"])
        colours = [{"key": k, "label": label, "value": th[k] or (_CP.PANEL_STOCK if k == "panel" else th["accent"]),
                    "own": bool(own.get(k)), "follows": not th[k],
                    # PAD-1513: with match on, a character's cards take its frame color here; this one is RANDOM's
                    "hint": ("each character's cards use its frame color; this one is for the RANDOM card"
                             if match and k in _CP.MATCH_ROLES else
                             ("the stock dark panel until you pick one" if k == "panel"
                              else "the frame's color until you pick one") if not th[k] else "")}
                   for k, label in _CP.COLOUR_ROLES]
        return {"title": th["title"], "colours": colours, "backdrop": bool(_CP.backdrop_path(project, th)),
                "dim": th["dim"], "dims": list(_CP.DIMS), "match": match}

    def _save_coop_chars(self, project, chars, what, was, now):
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        _CP.save_characters(project, chars)
        hist = history_log.diff_scalar("modes  co-op characters %s" % what, was, now)
        history_log.record(project, [hist] if hist else [])
        self._publish_coop_chars(project)
        return True

    def _coop_preview(self, project, chars):
        """The Characters dialog's still of the machine's pick screen for the row picked (``coop_ch_at``), written
        to the app's cache; ``{"path", "at", "seq"}`` or None."""
        from ...plugins.stern import coop_play as _CP
        from ...plugins.stern import title_reader as TR
        if not project or not chars["list"]:
            return None
        at = max(0, min(int(self.get("coop_ch_at") or 0), len(chars["list"])))
        try:
            png = _CP.preview(project, dict(chars, pick=True), _CP.words_for(), at)
        except Exception as e:                          # noqa: BLE001 - a picture that will not load: say so
            self._say("co-op characters: the preview could not be drawn: %s" % e)
            return None
        self._coop_seq = getattr(self, "_coop_seq", 0) + 1
        path = os.path.join(TR.cache_dir("coop_preview"), "pick_%d.png" % (self._coop_seq % 4))
        with open(path, "wb") as f:
            f.write(png)
        return {"path": path, "at": at, "seq": self._coop_seq}

    @rpc
    def coop_chars_show(self, i):
        """PAD-1031: the preview shows the pick screen of character *i* (RANDOM after the last)."""
        self.set(coop_ch_at=int(i))
        self._publish_coop_chars(self.project())
        return True

    @rpc
    def coop_char_picture(self, i, clear=False):
        """PAD-1031: Picture... on a character: a picture of the owner's copied into the project (``coop/``), shown on
        its pick screen; *clear* puts the generated panel back."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        if clear:
            chars["list"][int(i)]["picture"] = ""
            _CP.save_characters(project, chars)
        else:
            path = self.window.ask_open("modes_file", "Choose %s's picture" % chars["list"][int(i)]["name"],
                                        [("Pictures", "*.png *.jpg *.jpeg")])
            if not path:
                return False
            try:
                _CP.save_picture(project, int(i), path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op characters: %s's picture is %s" % (chars["list"][int(i)]["name"], os.path.basename(path)))
        self.set(coop_ch_at=int(i))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_char_video(self, i, clear=False):
        """PAD-1079: Video... on a character: a video of the owner's copied into the project (``coop/``), played in
        its pick card's portrait frame; *clear* puts its picture back."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        name = chars["list"][int(i)]["name"]
        if clear:
            _CP.save_video(project, int(i), None)
        else:
            path = self.window.ask_open("modes_file", "Choose %s's video" % name,
                                        [("Videos", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not path:
                return False
            try:
                _CP.save_video(project, int(i), path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op characters: %s's video is %s" % (name, os.path.basename(path)))
        self.set(coop_ch_at=int(i))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_chars_pictures(self):
        """PAD-1031: Pictures from folder...: every picture in a folder named after a character becomes its picture
        (the set a game's owners share: godzilla_1954.png ...)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or not _CP.load_characters(project)["list"]:
            return False
        folder = self.window.ask_folder("modes_file", "Choose the folder of character pictures")
        if not folder:
            return False
        try:
            found, missing = _CP.pictures_from_folder(project, folder)
        except _CP.CoopError as e:
            self._say(str(e))
            return False
        self._say("co-op characters: %d picture(s) from %s%s" % (found, os.path.basename(folder) or folder,
                  "; none for " + ", ".join(missing) if missing else ""))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_chars_look(self, key, value=None):
        """PAD-1079: one part of the pick's look: its title, a colour (``#rrggbb``; ``""`` the default again), how
        dark its background picture is drawn, or (PAD-1513, ``match``) whether each character's name and corners take
        its frame colour."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or not _CP.load_characters(project)["list"]:
            return False
        was = _CP.theme_of(_CP.load_characters(project).get("theme")).get(key, "")
        try:
            chars = _CP.save_look(project, str(key), value)
        except _CP.CoopError as e:
            self._say(str(e))
            return False
        now = _CP.theme_of(chars.get("theme")).get(key, "")
        hist = history_log.diff_scalar("modes  co-op pick look %s" % key, str(was) or "default", str(now) or "default")
        history_log.record(project, [hist] if hist else [])
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_chars_look_default(self):
        """PAD-1079: the pick's look as the app has it (the owner's title, colours and background gone)."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        _CP.save_look_default(project)
        hist = history_log.diff_scalar("modes  co-op pick look", "changed", "default")
        history_log.record(project, [hist] if hist else [])
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_intro(self, clear=False):
        """PAD-1114: Intro video...: a video of the owner's, with its own sound, that opens each co-op and team game
        (both flipper buttons skip it); *clear* takes it off."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        if clear:
            _CP.save_intro(project, None)
            self._say("co-op intro: none - co-op and team games start as the game's own do")
        else:
            path = self.window.ask_open("modes_file", "Choose the co-op and team games' intro video",
                                        [("Videos", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not path:
                return False
            try:
                _CP.save_intro(project, path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op intro: %s opens each co-op and team game" % os.path.basename(path))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_intro_show(self, value=""):
        """PAD-1476: the co-op intro's light show: one the game's own modes start (``"#211"``, the Lights page's
        picks), played with the intro; "" or "(none)" for none."""
        from ...plugins.stern import coop_play as _CP
        from ...plugins.stern import mode_project as _MPs
        project = self.project()
        if not project:
            return False
        num = _MPs.show_number(value) if isinstance(value, str) else 0
        prof = self._title()
        if num and prof is not None and not _MPs.game_show_ok(prof, value):    # PAD-1475 reopened: by any number
            self._say("co-op intro: %s cannot play the game's light show %d%s" % (
                prof.label, num, " (it stops the game)" if num in (prof.show_hangs or ()) else ""))
            return False
        chars = _CP.load_characters(project)
        if num:
            chars["intro_show"] = num
            self._say("co-op intro: the game's light show %d plays with it" % num)
        else:
            chars.pop("intro_show", None)
            self._say("co-op intro: no light show with it")
        _CP.save_characters(project, chars)
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_ceremony(self, clear=False):
        """PAD-1219: Awards video...: a video of the owner's that plays behind the co-op award cards at a co-op game's
        end (looped, silent, the game's HUD off the glass); *clear* takes it off (the game's End of Ball Bonus loop
        plays there instead)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        if clear:
            _CP.save_ceremony(project, None)
            self._say("co-op awards: no video of your own - the game's End of Ball Bonus loop plays behind the cards")
        else:
            path = self.window.ask_open("modes_file", "Choose the co-op awards ceremony's background video",
                                        [("Videos", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not path:
                return False
            try:
                _CP.save_ceremony(project, path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op awards: %s plays behind the award cards" % os.path.basename(path))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_char_picked(self, i, clear=False):
        """PAD-1123: a character's When picked clip: a video, or a picture, of the owner's that plays full screen once a
        teammate picks it; *clear* takes it off."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        name = chars["list"][int(i)]["name"]
        if clear:
            _CP.save_picked_clip(project, int(i), None)
            self._say("co-op characters: %s plays no clip once picked" % name)
        else:
            path = self.window.ask_open("modes_file", "Choose the video or picture %s shows once picked" % name,
                                        [("Videos and pictures", " ".join("*" + e for e in _CP.VIDEO_EXTS
                                                                          + _CP._PICTURE_EXTS))])
            if not path:
                return False
            try:
                _CP.save_picked_clip(project, int(i), path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op characters: %s shows %s once picked" % (name, os.path.basename(path)))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_select_sound(self, clear=False):
        """PAD-1611: Select music...: a music track of the owner's (a sound file, or a video's sound) looped while a
        teammate picks a character, the game's own music back once one is taken; *clear* takes it off (the pick plays
        with the game's own sounds)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        if clear:
            _CP.save_select_sound(project, None)
            self._say("co-op characters: no select music of your own - the pick plays with the game's own sounds")
        else:
            path = self.window.ask_open("modes_file", "Choose the music that loops while a teammate picks a character",
                                        [("Sounds", " ".join("*" + e for e in _CP.SOUND_EXTS)),
                                         ("A video's sound", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not path:
                return False
            try:
                _CP.save_select_sound(project, path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op characters: %s loops while a teammate picks a character" % os.path.basename(path))
        self._publish_coop_chars(project)
        return True

    def _coop_by_mode(self, project, chars):
        """PAD-1637: the Characters dialog's By music mode grid: ``{"modes": [{"m", "name"}], "rows": [{"kind",
        "label", "plain", "files": {"<m>": file name}}], "off"}`` - a row per co-op sound (the intro's, the select's,
        the ceremony's, each character's once picked), a column per music mode 2.. (the Audio tab's names; at least
        modes 2 to 4, as the Audio tab offers)."""
        from ...plugins.stern import coop_play as _CP
        from ...plugins.stern import service_menu as _SvM
        from ...plugins.stern import sound_modes as _SMo
        if not project:
            return {"modes": [], "rows": [], "off": ""}
        modes = _SMo.load(project)
        top = min(_CP.MODE_SOUND_MAX, max(4, modes.count, len(modes.names)))
        cols = [{"m": m, "name": modes.name(m)} for m in range(2, top + 1)]
        have = {}
        for kind, m, path in _CP.mode_sounds(project, chars):
            have.setdefault(kind, {})[str(m)] = os.path.basename(path)
        b = os.path.basename
        rows = []
        if _CP.intro_path(project, chars) or have.get("intro"):    # the intro's sound plays only over an intro video
            rows.append({"kind": "intro", "label": "Intro sound", "plain": b(_CP.intro_path(project, chars)),
                         "none": "no intro video", "files": have.get("intro", {})})
        if chars["pick"]:
            rows.append({"kind": "select", "label": "Select music", "plain": b(_CP.select_sound_path(project, chars)),
                         "files": have.get("select", {})})
            rows.append({"kind": "ceremony", "label": "Awards music",
                         "plain": b(_CP.ceremony_sound_path(project, chars)), "files": have.get("ceremony", {})})
            for i, c in enumerate(chars["list"]):
                k = "picked%d" % (i + 1)
                rows.append({"kind": k, "label": "%s once picked" % c["name"],
                             "plain": b(_CP.picked_sound_source(project, c)), "none": "none",
                             "files": have.get(k, {})})
        off = ""
        try:
            if "music_mode" in _SvM.off_keys(project):
                off = ("MUSIC MODE is not ticked on the Service menu tab, so a Write leaves these out and each sound "
                       "plays its own. Tick its row there to put them on the card.")
        except Exception:                               # noqa: BLE001 - unreadable: say nothing
            pass
        return {"modes": cols, "rows": rows, "off": off}

    @rpc
    def coop_mode_sound(self, kind, mode, clear=False):
        """PAD-1637: a cell of the By music mode grid: co-op sound *kind* (intro, select, ceremony, picked<n>)'s own
        file in music mode *mode* (2..); *clear* takes it off (that mode plays mode 1's)."""
        from ...plugins.stern import coop_play as _CP
        from ...plugins.stern import sound_modes as _SMo
        project = self.project()
        if not project:
            return False
        kind, mode = str(kind), int(mode)
        chars = _CP.load_characters(project)
        if kind.startswith("picked"):
            try:
                i = int(kind[6:]) - 1
            except ValueError:
                return False
            if not 0 <= i < len(chars["list"]):
                return False
            what = "%s's sound once picked" % chars["list"][i]["name"]
        elif kind in _CP.MODE_SOUND_KINDS:
            i = -1
            what = {"intro": "the intro's sound", "select": "the select music", "ceremony": "the awards music"}[kind]
        else:
            return False
        name = _SMo.load(project).name(mode)
        try:
            if clear:
                if i >= 0:
                    _CP.save_picked_mode_sound(project, i, mode, None)
                else:
                    _CP.save_mode_sound(project, kind, mode, None)
                self._say("co-op: in music mode %d (%s) %s is mode 1's again" % (mode, name, what))
            else:
                path = self.window.ask_open("modes_file", "Choose %s in music mode %d (%s)" % (what, mode, name),
                                            [("Sounds", " ".join("*" + e for e in _CP.SOUND_EXTS)),
                                             ("A video's sound", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
                if not path:
                    return False
                if i >= 0:
                    _CP.save_picked_mode_sound(project, i, mode, path)
                else:
                    _CP.save_mode_sound(project, kind, mode, path)
                self._say("co-op: in music mode %d (%s) %s is %s" % (mode, name, what, os.path.basename(path)))
        except _CP.CoopError as e:
            self._say(str(e))
            return False
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_ceremony_sound(self, clear=False):
        """PAD-1317: Awards music...: a music track of the owner's (a sound file, or a video's sound) played while the
        co-op award cards show at a co-op or team game's end; *clear* takes it off (the cards show with the game's own
        sounds)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        if clear:
            _CP.save_ceremony_sound(project, None)
            self._say("co-op awards: no music of your own - the award cards show with the game's own sounds")
        else:
            path = self.window.ask_open("modes_file", "Choose the music the co-op awards ceremony plays",
                                        [("Sounds", " ".join("*" + e for e in _CP.SOUND_EXTS)),
                                         ("A video's sound", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not path:
                return False
            try:
                _CP.save_ceremony_sound(project, path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op awards: %s plays while the award cards show" % os.path.basename(path))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_char_picked_sound(self, i, clear=False):
        """PAD-1123: a character's When picked sound: a sound file of the owner's (or a video's sound) played once a
        teammate picks it; *clear* takes it off (a picked video's own sound plays then, if it has one)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        name = chars["list"][int(i)]["name"]
        if clear:
            _CP.save_picked_sound(project, int(i), None)
            self._say("co-op characters: %s plays no sound of its own once picked" % name)
        else:
            path = self.window.ask_open("modes_file", "Choose the sound %s plays once picked" % name,
                                        [("Sounds", " ".join("*" + e for e in _CP.SOUND_EXTS)),
                                         ("A video's sound", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not path:
                return False
            try:
                _CP.save_picked_sound(project, int(i), path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op characters: %s plays %s once picked" % (name, os.path.basename(path)))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_chars_bonus(self, on):
        """PAD-1123: whether each teammate's character shows on their End of Ball Bonus (its picture, or its video, and its
        name across the picture's foot: the portrait in the bottom-right corner)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or not _CP.load_characters(project)["list"]:
            return False
        was = bool(_CP.load_characters(project).get("bonus"))
        return self._save_coop_chars(project, dict(_CP.load_characters(project), bonus=bool(on)), "on the bonus",
                                     "on" if was else "off", "on" if on else "off")

    @rpc
    def coop_chars_backdrop(self, clear=False):
        """PAD-1079: Background...: a picture of the owner's behind every pick card (and award card); *clear* puts
        the panel back."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or not _CP.load_characters(project)["list"]:
            return False
        if clear:
            _CP.save_backdrop(project, None)
        else:
            path = self.window.ask_open("modes_file", "Choose the pick screen's background picture",
                                        [("Pictures", "*.png *.jpg *.jpeg")])
            if not path:
                return False
            try:
                _CP.save_backdrop(project, path)
            except _CP.CoopError as e:
                self._say(str(e))
                return False
            self._say("co-op characters: the pick's background is %s" % os.path.basename(path))
        self._publish_coop_chars(project)
        return True

    @rpc
    def coop_char_colour(self, i, colour=""):
        """PAD-1079: one character's own frame colour on its cards (``""``: the look's)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        c = chars["list"][int(i)]
        was, c["colour"] = c.get("colour") or "", _CP.clean_colour(colour)
        self.set(coop_ch_at=int(i))
        return self._save_coop_chars(project, chars, "%s color" % c["name"], was or "the look's",
                                     c["colour"] or "the look's")

    @rpc
    def coop_chars_refresh(self):
        """PAD-1031: the Co-op characters dialog's rows and the abilities read off the project's card (cached)."""
        self._publish_coop_chars(self.project())
        return True

    @rpc
    def coop_chars_pick(self, on):
        """PAD-1031: whether each teammate picks a character at their first ball."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        chars = _CP.load_characters(project)
        was = chars["pick"]
        chars["pick"] = bool(on)
        return self._save_coop_chars(project, chars, "pick", "on" if was else "off", "on" if on else "off")

    @rpc
    def coop_chars_time(self, seconds):
        """PAD-1044: the seconds each teammate has to pick (0: no limit, the Action button takes one)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        chars = _CP.load_characters(project)
        was = chars["time"]
        chars["time"] = _CP.pick_time(seconds)
        name = lambda t: "%d s" % t if t else "no limit"                                   # noqa: E731
        return self._save_coop_chars(project, chars, "time to pick", name(was), name(chars["time"]))

    @rpc
    def coop_char_set(self, i, name=None, sub=None, header=None, text=None):
        """PAD-1031: rename one character; PAD-1056: or another sub header (the smaller line under its name on
        its cards, "" none); round 6: or its own header
        (the badge's words in place of its powers', "" the powers'); PAD-1363: or its own card text (the words under
        the badge in place of its powers' lines, "" the powers')."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        c = chars["list"][int(i)]
        if name is not None:
            if not _CP.clean_name(name):
                return False
            was, c["name"] = c["name"], _CP.clean_name(name)
            return self._save_coop_chars(project, chars, "%d name" % (int(i) + 1), was, c["name"])
        if sub is not None:
            was, c["sub"] = c["sub"], _CP.clean_sub(sub)
            return self._save_coop_chars(project, chars, "%s sub header" % c["name"], was or "none", c["sub"] or "none")
        if header is not None:
            was, c["header"] = c["header"], _CP.clean_header(header)
            return self._save_coop_chars(project, chars, "%s header" % c["name"], was or "its powers'",
                                         c["header"] or "its powers'")
        if text is not None:
            was, c["text"] = c["text"], _CP.clean_text(text)
            return self._save_coop_chars(project, chars, "%s card text" % c["name"], was or "its powers'",
                                         c["text"] or "its powers'")
        return False

    @rpc
    def coop_char_no_powers(self, i):
        """PAD-2701: take every power off a character."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        c = chars["list"][int(i)]
        was = ", ".join(c["powers"]) or "none"
        c["powers"], c["ability"] = [], ""
        return self._save_coop_chars(project, chars, "%s powers" % c["name"], was, "none")

    @rpc
    def coop_char_power(self, i, key, on):
        """Round 6: one power on or off a character. Refused (False, and the dialog's note says so) when it would
        ask the runtime for more of a kind than one character has room for (coop_play.LIMITS)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]) or str(key) not in {p[0] for p in _CP.POWERS}:
            return False
        c = chars["list"][int(i)]
        keys = [k for k in c["powers"] if k != key]
        if on:
            keys.append(str(key))
            _why, pw = _CP.project_powers(project)
            got = _CP.compose(keys, {p["key"]: p for p in pw})
            if got["over"]:
                self._coop_refused = ("%s cannot take %s too: one character has room for %s. Take a power off "
                                      "first." % (c["name"], _CP.character_words({"powers": [key]}),
                                                  ", ".join("%d %s parts" % (_CP.LIMITS[k], k) if k != "length"
                                                            else "%d characters of abilities" % _CP.MAX_CFG
                                                            for k in got["over"])))
                self._publish_coop_chars(project)
                return False
        was = ", ".join(c["powers"]) or "none"
        c["powers"] = keys
        c["ability"] = _CP.bundle_of(keys)
        return self._save_coop_chars(project, chars, "%s powers" % c["name"], was, ", ".join(keys) or "none")

    @rpc
    def coop_char_time(self, i, key, value):
        """PAD-1367: the time of one of a character's timed powers (coop_play.TIMED: the Action save's seconds, the
        seconds added to the battle timers, how much longer a ball save or timer lasts)."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        key = str(key)
        if not chars or not 0 <= int(i) < len(chars["list"]) or key not in _CP.TIMED:
            return False
        try:
            value = int(value)
        except (TypeError, ValueError):
            return False
        if value not in _CP.TIMED[key][2]:
            return False
        c = chars["list"][int(i)]
        stock = _CP.TIMED[key][1]
        was = _CP.time_label(key, c["times"].get(key, stock))
        c["times"] = dict(c["times"], **{key: value})
        return self._save_coop_chars(project, chars, "%s %s time" % (c["name"], key), was,
                                     _CP.time_label(key, value))

    @rpc
    def coop_char_add(self):
        """PAD-1031: one more character (named CHARACTER n, no ability yet); each teammate picks once there is one."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        chars = _CP.load_characters(project)
        if len(chars["list"]) >= _CP.MAX_CHARACTERS:
            return False
        names = {c["name"] for c in chars["list"]}
        n = len(chars["list"]) + 1
        while "CHARACTER %d" % n in names:
            n += 1
        chars["list"].append({"name": "CHARACTER %d" % n, "sub": "", "ability": "", "picture": ""})
        chars["pick"] = True
        return self._save_coop_chars(project, chars, "count", str(len(chars["list"]) - 1), str(len(chars["list"])))

    @rpc
    def coop_char_remove(self, i):
        """PAD-1031: take one character out."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        chars = _CP.load_characters(project) if project else None
        if not chars or not 0 <= int(i) < len(chars["list"]):
            return False
        gone = chars["list"].pop(int(i))
        return self._save_coop_chars(project, chars, "removed", gone["name"], "")

    #: PAD-1558: the panel's Style when none is chosen
    COOP_STYLE_TIP = ("How a co-op or team game plays when no style was chosen for it on the start menu's own step: "
                      "Start pressed on CO-OP, a co-op game begun from the Insider Connected Home Team screen, or the "
                      "right flipper held at Start. Characters and Enhanced give each player a character pick at their "
                      "first ball (Enhanced with its special ability); Normal plays the game as it is. A style picked "
                      "on the start menu (both flipper buttons, Action on CO-OP) always wins, and the game's own "
                      "Standard and challenges are never changed. Needs the characters' pick on.")

    #: Nathan Hestley (2026-12-01): the Co-op & Teams grid (Play options > Co-op & Teams)
    COOP_GRID_TIP = ("The styles each game offers on this card. Unticked, the start menu never offers it; with one "
                     "style left a game has no style step and plays it. The game's own Standard and challenges at "
                     "Normal are always there. The service menu can only choose from what is ticked here.")
    COOP_CHARS_NEEDED = "Needs the co-op characters' pick on (Characters... under Co-op play)."

    @rpc
    def set_coop_grid(self, group, style, on):
        """Nathan Hestley (2026-12-01): tick or untick one cell of the Co-op & Teams grid."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or group not in _CP.GRID_GROUPS or style not in _CP.STYLES_DEFAULT:
            return False
        if (group, style) in _CP.GRID_ALWAYS:
            return False
        was = bool(_CP.save_grid(project, group, style, bool(on)) & _CP.grid_bit(group, style))
        name = "%s %s" % (_CP.GRID_GROUP_LABELS[group], _CP.STYLE_LABELS[style])
        hist = history_log.diff_scalar("modes  co-op grid " + name.lower(), "offered" if was else "not offered",
                                       "offered" if on else "not offered")
        history_log.record(project, [hist] if hist else [])
        self._say("co-op grid: %s %s" % (name, "offered" if on else "not offered"))
        self._publish_coop(project)
        return True

    @rpc
    def set_coop_alt_default(self, key, value):
        """Nathan Hestley (2026-12-01): the value MODES AVAILABLE ("avail") or STYLE SELECTION ("pick") starts on."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        try:
            was = _CP.save_alt_default(project, key, value)
        except ValueError:
            return False
        names = dict(zip(_CP.AVAIL_KEYS, _CP.AVAIL_NAMES)) if key == "avail" else dict(zip(_CP.PICK_KEYS,
                                                                                          _CP.PICK_NAMES))
        what = "modes available" if key == "avail" else "style selection"
        hist = history_log.diff_scalar("modes  co-op " + what + " starts on", names[was], names[value])
        history_log.record(project, [hist] if hist else [])
        self._say("co-op: the service menu's %s starts on %s" % (what.upper(), names[value]))
        self._publish_coop(project)
        return True

    @rpc
    def set_coop_style(self, style):
        """PAD-1558: the project's default co-op style (normal, characters or enhanced)."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        was = _CP.save_style(project, style)
        now = _CP.load_style(project)
        hist = history_log.diff_scalar("modes  co-op style when none is chosen", was, now)
        history_log.record(project, [hist] if hist else [])
        self._say("co-op style when none is chosen: %s%s" % (now, "" if _CP.load_characters(project).get("pick")
                                                               else " (the characters' pick is off: Normal on the card)"))
        self._publish_coop(project)
        return True

    @rpc
    def set_coop(self, on):
        """Tick or untick co-op play for this project (PAD-1017)."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return False
        if on and self._coop_locked(_CP.title_refusal(_CP.project_title(project))):   # PAD-1062: co-op of its own
            self._publish_coop(project)
            return False
        was = _CP.save(project, bool(on))
        hist = history_log.diff_scalar("modes  co-op play", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("co-op play: %s" % ("the card gets co-op play at the next Write" if on else "no co-op play on the card"))
        self._publish_coop(project)
        return True

    #: PAD-1053 (DoomWalrus666): the co-op settings file (plugins/stern/coop_play.py "the co-op settings file")
    COOP_SAVE_TIP = ("Saves every co-op setting of this project to one file: co-op on, the service menu switch, the "
                     "awards, the characters with their abilities and time to pick, and each character's picture. "
                     "Load... puts them into any project.")
    COOP_LOAD_TIP = ("Loads a co-op settings file Save... wrote (or a characters file) in place of this project's "
                     "co-op settings, pictures included.")

    @rpc
    def coop_settings_save(self, path=None):
        """PAD-1053: Save... - the project's co-op settings to a zip (pictures included) or a .json. Returns the
        file's path, or None."""
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project or not _CP.settings_saved(project):
            return None
        if not path:
            prof = _CP.project_title(project)
            stem = re.sub(r'[\\/:*?"<>|]+', "_", "%s co-op" % (prof.label if prof is not None else
                          os.path.basename(os.path.normpath(project)))).strip()
            path = self.window.ask_save("modes_file", "Save the co-op settings to a file", initialfile=stem + ".zip",
                                        filetypes=[("PAD co-op settings", "*.zip"), ("Without pictures", "*.json")],
                                        defaultextension=".zip")
        if not path:
            return None
        try:
            got = _CP.export_settings(project, path)
        except _CP.CoopError as e:
            compat.messagebox.showinfo("Save co-op settings", str(e))
            return None
        self._say("co-op settings saved to %s: %d character(s), %d picture(s)%s" % (
            path, got["characters"], got["pictures"],
            "; a .json carries no pictures, %d left out (save a .zip to keep them)" % got["left_out"]
            if got["left_out"] else ""))
        return path

    @rpc
    def coop_settings_load(self, path=None, _sure=False):
        """PAD-1053: Load... - a co-op settings file in place of the project's co-op settings, asked first when it
        has some. Returns what came in (:func:`coop_play.import_settings`), or None."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP
        project = self.project()
        if not project:
            return None
        if not path:
            path = self.window.ask_open("modes_file", "Load co-op settings from a file",
                                        [("PAD co-op settings", "*.zip *.json"), ("All files", "*.*")])
        if not path:
            return None
        if not _sure and _CP.settings_saved(project) and not compat.messagebox.askyesno(
                "Load co-op settings", "Load %s in place of this project's co-op settings?"
                % os.path.basename(path)):
            return None
        try:
            got = _CP.import_settings(project, path)
        except _CP.CoopError as e:
            compat.messagebox.showinfo("Load co-op settings", str(e))
            return None
        hist = history_log.diff_scalar("modes  co-op settings", "", "loaded from %s" % os.path.basename(path))
        history_log.record(project, [hist] if hist else [])
        prof = _CP.project_title(project)
        other = got["made_for"] and prof is not None and got["made_for"] != prof.label
        pics = " with %d picture(s)" % got["pictures"] if got["pictures"] else ""
        if got["preset"]:
            text = "Loaded %d character(s) from %s." % (got["characters"], os.path.basename(path))
        else:
            text = "Loaded the co-op settings in %s: co-op play %s, %d character(s)%s, and the awards." % (
                os.path.basename(path), "on" if _CP.load(project) else "off", got["characters"], pics)
        if other:
            text += ("\n\nThey were made for %s. An ability or award this game has not got is left off the card."
                     % got["made_for"])
        self._say(text.replace("\n\n", " "))
        self.set(coop_ch_at=0)
        self._publish_coop(project)                     # the dialogs read the rest when they open
        compat.messagebox.showinfo("Load co-op settings", text)
        return got

    #: PAD-1022: inactivity pausing the timers (plugins/stern/idle_pause.py), offered on the games whose own timers
    #: ignore their ALLOW INACTIVITY TO PAUSE TIMERS setting (Guardians of the Galaxy). It runs on the mode runtime; a
    #: card with it and no modes keeps its scores on Insider Connected, as the picture settings do
    IDLE_TIP = (
        "This game has the setting ALLOW INACTIVITY TO PAUSE TIMERS but ignores it. With this on, the card makes it "
        "work: while the setting is on (it is by default), the missions' clocks and the hurry-ups wait when nobody "
        "has scored for 6 seconds, as on Stern's other games, and run on at the next score. The music keeps playing. "
        "Write puts it on the card.")

    def _publish_idle(self, project):
        """PAD-1022: the Inactivity pauses timers tick, shown only for a game that ignores its own setting, and under
        it what the card does, or in red why it cannot."""
        from ...plugins.stern import idle_pause as _IP
        prof = _IP.project_title(project) if project else None
        shown = bool(project) and prof is not None and not _IP.title_refusal(prof)
        on = bool(project) and _IP.load(project)
        note, kind = "", ""
        if on:
            why = _IP.title_refusal(prof)
            if why:
                note, kind = why, "err"
            else:
                note = _IP.NOTE
        self.set(idle_shown=shown or on, idle_on=on, idle_note=note, idle_note_kind=kind)

    @rpc
    def set_idle_pause(self, on):
        """Tick or untick inactivity pausing the timers for this project (PAD-1022)."""
        from ...core import history_log
        from ...plugins.stern import idle_pause as _IP
        project = self.project()
        if not project:
            return False
        was = _IP.save(project, bool(on))
        hist = history_log.diff_scalar("modes  inactivity pauses timers", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("inactivity pauses timers: %s" % ("the card gets it at the next Write" if on
                                                    else "not on the card"))
        self._publish_idle(project)
        return True

    ASK_TIP = (
        "Asks each player with saved progress at their first ball whether to use it. Answering No starts that game from "
        "the beginning and keeps what was saved. Off by default. Write puts it on the card.")

    def _publish_ask(self, project):
        """PAD-2829: the Ask about saved progress tick (plugins/stern/saved_question.py), shown for a project with a mode
        that keeps progress between games, and under it what the card does, or in red why it asks nobody."""
        from ...plugins.stern import clip_variants as _CV
        from ...plugins.stern import saved_progress as _SP
        from ...plugins.stern import saved_question as _SQ
        on = bool(project) and _SQ.load(project)
        prof = _CV.project_title(project) if project else None
        shown = bool(project) and _SP.project_wants(project) and not _SQ.problem(project, prof)
        why = _SQ.problem(project, prof) if on else ""
        self.set(ask_shown=shown or on, ask_on=on, ask_note=why or (_SQ.NOTE if on else ""), ask_note_kind="err" if why else "")

    @rpc
    def set_saved_ask(self, on):
        """Tick or untick asking each player whether to use their saved progress (PAD-2829)."""
        from ...core import history_log
        from ...plugins.stern import saved_question as _SQ
        project = self.project()
        if not project:
            return False
        was = _SQ.save(project, bool(on))
        hist = history_log.diff_scalar("modes  ask about saved progress", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("ask about saved progress: %s" % ("the card gets it at the next Write" if on else "not on the card"))
        self._publish_ask(project)
        return True

    #: PAD-1894: phone Wi-Fi QR codes (plugins/stern/wifi_qr.py), offered on the games whose port names the game's
    #: store of a scanned Wi-Fi code. It runs on the mode runtime and changes no score, so a card with it and no modes
    #: keeps its scores on Insider Connected
    WQR_TIP = (
        "Lets the machine join Wi-Fi from the QR code a phone shows when it shares its Wi-Fi, as well as from "
        "Stern's own code. Off by default. Write puts it on the card.")

    def _publish_wifi_qr(self, project):
        """PAD-1894: the Phone Wi-Fi QR codes tick, shown only for a game the app can find the scan of, and under it
        what the card does, or in red why it cannot."""
        from ...plugins.stern import wifi_qr as _WQ
        prof = _WQ.project_title(project) if project else None
        shown = bool(project) and prof is not None and not _WQ.title_refusal(prof)
        on = bool(project) and _WQ.load(project)
        note, kind = "", ""
        if on:
            why = _WQ.title_refusal(prof)
            if why:
                note, kind = why, "err"
            else:
                note = _WQ.NOTE
        self.set(wqr_shown=shown or on, wqr_on=on, wqr_note=note, wqr_note_kind=kind)

    @rpc
    def set_wifi_qr(self, on):
        """Tick or untick phone Wi-Fi QR codes for this project (PAD-1894)."""
        from ...core import history_log
        from ...plugins.stern import wifi_qr as _WQ
        project = self.project()
        if not project:
            return False
        was = _WQ.save(project, bool(on))
        hist = history_log.diff_scalar("modes  phone wi-fi qr codes", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("phone Wi-Fi QR codes: %s" % ("the card gets them at the next Write" if on
                                                else "not on the card"))
        self._publish_wifi_qr(project)
        return True

    #: PAD-1041: Prolonged Competition on the start menu (plugins/stern/prolonged_comp.py), as Venom and Dungeons &
    #: Dragons have it: every game a Competition game until the machine is switched off. It runs on the mode runtime and,
    #: like the game's own Competition, keeps the card on Insider Connected
    COMP_TIP = (
        "Adds PROLONGED COMPETITION to the game's start menu (hold both flipper buttons in attract), as Venom and "
        "Dungeons & Dragons have it. Picked, every game is a Competition game (all randomness removed) until the "
        "machine is switched off; picked again, it ends. Write puts it on the card.")

    def _publish_comp(self, project):
        """PAD-1041: the Prolonged Competition tick, shown for a game whose start menu the app knows (and that has none
        of its own), and under it what the card does, or in red why it cannot."""
        from ...plugins.stern import prolonged_comp as _PCo
        prof = _PCo.project_title(project) if project else None
        shown = bool(project) and prof is not None and not _PCo.title_refusal(prof)
        on = bool(project) and _PCo.load(project)
        note, kind = "", ""
        if on:
            why = _PCo.title_refusal(prof)
            if why:
                note, kind = why, "err"
            else:
                note = _PCo.NOTE
        self.set(comp_shown=shown or on, comp_on=on, comp_note=note, comp_note_kind=kind)

    @rpc
    def set_prolonged_comp(self, on):
        """Tick or untick Prolonged Competition for this project (PAD-1041)."""
        from ...core import history_log
        from ...plugins.stern import prolonged_comp as _PCo
        project = self.project()
        if not project:
            return False
        was = _PCo.save(project, bool(on))
        hist = history_log.diff_scalar("modes  prolonged competition", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("prolonged competition: %s" % ("the card gets it at the next Write" if on else "not on the card"))
        self._publish_comp(project)
        return True

    def _publish_timed(self, project):
        """PAD-2778: the Timed game tick and its minutes, shown for a game that can have one. Both are the Service menu
        tab's TIMED GAME row: its tick and its starting value."""
        from ...plugins.stern import timed_game as _TG
        why = _TG.title_refusal(_TG.project_title(project)) if project else _TG.NO_TITLE
        on = bool(project) and _TG.wanted(project)
        self.set(timed_shown=not why or on, timed_on=on, timed_minutes=_TG.load_minutes(project),
                 timed_note=(why or _TG.NOTE) if on else "", timed_note_kind="err" if on and why else "")

    @rpc
    def set_timed_game(self, on):
        """Tick or untick the timed game for this project (PAD-2778): the Service menu tab's TIMED GAME row."""
        from ...plugins.stern import timed_game as _TG
        return bool(self.window.service("svcmenu").set_row(_TG.KEY, bool(on)))

    @rpc
    def set_timed_minutes(self, minutes):
        """The minutes each player of a timed game gets until an operator changes them at the machine (PAD-2778)."""
        from ...plugins.stern import timed_game as _TG
        return bool(self.window.service("svcmenu").set_value(_TG.KEY, _TG.row_default(minutes)))

    #: PAD-1204: the score feed (plugins/stern/score_feed.py): each game's final scores posted to the owner's own server,
    #: for a scoreboard of their own (C0untDeM0net: "a high score display external from the games running on a TV")
    FEED_TIP = (
        "After every game the machine sends the players' final scores, and the Insider Connected account of each "
        "player who was logged in, to a server of your own on your network (a high-score board on a TV, a "
        "spreadsheet, a home automation hub...). It is one JSON message a game, posted to the address you give. "
        "Nothing goes to Stern, and the game's own scoring is not touched. Write puts it on the card.")
    FEED_URL_TIP = (
        "Where the machine posts each game's scores: http://, your server's IP address on your network, its port "
        "and path, like http://192.168.1.50:8080/scores. The machine looks no names up and does not do https.")

    def _publish_feed(self, project):
        """PAD-1204: the Score feed tick, shown for a game whose end the app can see, its address box once ticked, and
        under it what the card does, or in red why it cannot."""
        if self._title_feed():                               # PAD-2101: a JJP or Spooky game's is kept with its modes
            self._publish_feed_title()
            return
        _SF = self._project_feed()
        prof = _SF.project_title(project) if project else None
        shown = bool(project) and prof is not None and not _SF.title_refusal(prof)
        on, url = _SF.own(project) if project else (False, "")      # PAD-1479: online co-op shows on its own box
        note, kind = "", ""
        if on:
            why = _SF.title_refusal(prof) or _SF.url_problem(url)
            if why:
                note, kind = why, "err"
            else:
                note = _SF.NOTE
        live = bool(project) and _SF.live_on(project)                   # PAD-1575: also during the game
        asks = hasattr(_SF, "initials_on")                              # PAD-2645: Spike 1 asks for initials
        initials = asks and bool(project) and _SF.initials_on(project)
        pages = getattr(_SF, "PAGES", False)                            # PAD-2756: SAM's are the game's own page
        self.set(feed_shown=shown or on, feed_modes=False, feed_no_votes="", feed_tip=getattr(_SF, "TIP", self.FEED_TIP), feed_on=on, feed_url=url,
                 feed_url_tip=getattr(_SF, "URL_TIP", self.FEED_URL_TIP),
                 feed_serial=getattr(_SF, "SERIAL", False), feed_relay_tip=getattr(_SF, "RELAY_TIP", ""),   # PAD-2575
                 feed_note=note, feed_note_kind=kind,
                 feed_initials=initials, feed_initials_label=getattr(_SF, "INITIALS_LABEL", ""),
                 feed_initials_tip=getattr(_SF, "INITIALS_TIP", ""),
                 feed_sounds=self._feed_sounds(project) if initials and pages else [],
                 feed_lights=self._feed_lights(project) if initials and pages else None,
                 feed_placeholder=_SF.PLACEHOLDER,                          # the Network tab shows the contract
                 feed_contract=(_SF.contract(url, initials) if asks else
                                _SF.contract(url, getattr(self, "mfr", None)) if getattr(_SF, "BY_PLATFORM", False) else
                                _SF.contract(url)),                 # PAD-2806: Stern's, what this platform sends
                 feed_live=live, feed_live_label=_SF.LIVE_LABEL, feed_live_tip=_SF.LIVE_TIP,
                 feed_live_note=_SF.LIVE_NOTE if on and live and kind != "err" else "",
                 feed_overlay_tip=_SF.OVERLAY_TIP)
        self._feed_published()

    @staticmethod
    def _feed_sounds(project):
        """PAD-2695: the sounds of a Spike 1 game's Send scores? and initials pages."""
        from ...plugins.stern import spike1_initials_sounds as _IS
        return _IS.rows(project)

    @staticmethod
    def _feed_lights(project):
        """PAD-2700: what the playfield's lamps do while those pages are up."""
        from ...plugins.stern import spike1_initials_lights as _IL
        return _IL.row(project)

    def _project_feed(self):
        """The score_feed module of a maker whose feed is kept in the project: Chicago Gaming's (PAD-2383), Stern
        Spike 1's (PAD-2575), Stern SAM's and Whitestar's (PAD-2756), Pedretti's (PAD-2736) or Stern's."""
        try:
            cgc, s1 = self._cgm_on(), self._s1m_on()
            caps = getattr(self.mfr, "capabilities", None)
            sam, ws, ped = (bool(getattr(caps, k, False)) for k in ("sam_feed", "whitestar_feed", "ped_feed"))
        except AttributeError:                              # no window (the tests' bare tab)
            cgc = s1 = sam = ws = ped = False
        if cgc:
            from ...plugins.cgc import score_feed
        elif s1:
            from ...plugins.stern import spike1_score_feed as score_feed
        elif sam:
            from ...plugins.stern import sam_score_feed as score_feed
        elif ped:
            from ...plugins.pedretti import score_feed
        elif ws:
            from ...plugins.stern import whitestar_score_feed as score_feed
        else:
            from ...plugins.stern import score_feed
        return score_feed

    def _feed_published(self):
        """PAD-2273: the Score feed page and its dot in the left menu are the Network tab's to set."""
        try:
            net = self.window.service("network")
        except AttributeError:                              # no window (the tests' bare tab)
            return
        if net is not None:
            net.refresh_subs()

    #: PAD-2370: a maker whose modes and options live in the title's mode folder -> (this tab says its page is on,
    #: its selected card, the label on its page, that page's refresh)
    TITLE_STORES = {"jjp": ("_jjp_on", "_jjp_card", "_jjp_label", "jjp_refresh"),
                    "spooky": ("_spk_on", "_spk_card", "_spk_label", "spk_refresh"),
                    "pb": ("_pb_on", "_pb_card", "_pb_label", "pb_refresh"),
                    "bof": ("_bof_on", "_bof_card", "_bof_label", "bof_refresh"),
                    "ap": ("_proc_on", "_apm_card", "_apm_label", "apm_refresh"),
                    "dp": ("_proc_on", "_dpm_card", "_dpm_label", "dpm_refresh"),
                    "s1m": ("_proc_on", "_s1m_card", "_s1m_label", "s1m_refresh"),
                    "cgm": ("_proc_on", "_cgm_card", "_cgm_label", "cgm_refresh"),
                    "pgm": ("_proc_on", "_pgm_card", "_pgm_label", "pgm_refresh")}

    def title_store(self):
        """PAD-2370: ``(maker's key, its custom-modes module, title label, selected card)`` when the open game keeps
        its options in its title's mode folder (label "" = no card, or one the app has no title for); else None."""
        from ...plugins import title_store as _TS
        for key, (on, card, _label, _refresh) in self.TITLE_STORES.items():
            got = getattr(self, on)()
            if not got or (on == "_proc_on" and card != "_%s_card" % got):
                continue
            SM, path = _TS.store(key), getattr(self, card)()
            return key, SM, SM.label_for_card(path) or "", path
        return None

    def mode_folders(self):
        """The open game's mode folders that sit beside the app's settings, not in the project
        (PAD-2430: the File locations window). Stern Spike 2's are in the project."""
        got = self.title_store()
        if not got:
            return []
        SM, label = got[1:3]
        folder = SM.title_dir(label, seed=False) if label else ""
        return [folder] if folder and os.path.isdir(folder) else []

    def _title_feed(self):
        """PAD-2101: ``(score_feed module, title label)`` when the selected card is a Jersey Jack or Spooky game's,
        whose feed is kept in its mode folder; else None (Stern's is kept in the project)."""
        if self._jjp_on():
            from ...plugins.jjp import custom_modes as _CM, score_feed as _JF
            return _JF, _CM.label_for_card(self._jjp_card())
        if self._spk_feed_on():
            from ...plugins.spooky import custom_modes as _CM, score_feed as _KF
            return _KF, _CM.label_for_card(self._spk_card())
        if self._pb_feed_on():                              # PAD-2120: a Pinball Brothers game's, the same way
            from ...plugins.pb import custom_modes as _CM, score_feed as _PF
            return _PF, _CM.label_for_card(self._pb_card())
        if self._bof_feed_on():                             # PAD-2156: a Barrels of Fun game's, the same way
            from ...plugins.bof import custom_modes as _CM, score_feed as _BF
            return _BF, _CM.label_for_card(self._bof_card())
        proc = self._proc_feed_on()                         # PAD-2155: American Pinball / Dutch Pinball
        if proc:
            from ...plugins import proc_modes as _PM
            key = proc[:2]
            return _PM.score_feed(key), _PM.maker(key).label_for_card(getattr(self, "_%s_card" % proc)())
        return None

    def _pb_feed_on(self):
        try:
            return self._pb_on()
        except AttributeError:                              # no window (the tests' bare tab)
            return False

    def _bof_feed_on(self):
        try:
            return self._bof_on()
        except AttributeError:                              # no window (the tests' bare tab)
            return False

    def _proc_feed_on(self):
        try:
            proc = self._proc_on()
            return proc if proc in ("apm", "dpm") else ""      # PAD-2162: Spike 1 has no score feed
        except AttributeError:                              # no window (the tests' bare tab)
            return ""

    def _spk_feed_on(self):
        try:
            return self._spk_on()
        except AttributeError:                              # no window (the tests' bare tab)
            return False

    def _publish_feed_title(self):
        """PAD-2101: the Score feed for the selected Jersey Jack or Spooky card's game (plugins/mode_feed.py): shown
        for a game whose end its mode runtime can see, kept in the game's mode folder and sent with its modes."""
        from ...core import initials_lights as _IL
        JF, label = self._title_feed()
        why = JF.title_refusal(label)
        on, url = JF.load(label)
        note, kind = "", ""
        if on:
            bad = why or JF.url_problem(url)
            says = getattr(JF, "note", None)                # Barrels of Fun: each title has its own way there
            note, kind = (bad, "err") if bad else (says(label) if says else JF.NOTE, "")
        live = JF.live_on(label)
        asks = hasattr(JF, "initials_on")                   # PAD-2645: Jersey Jack's runtime can ask the players
        initials = asks and JF.initials_on(label)
        self.set(feed_sounds=[], feed_lights=_IL.row(JF.initials_lights(label)) if initials else None,     # PAD-2816
                 feed_shown=not why or on, feed_modes=True, feed_serial=False, feed_on=on, feed_url=url, feed_note=note,
                 feed_note_kind=kind, feed_tip=JF.TIP, feed_url_tip=self.FEED_URL_TIP,
                 feed_placeholder=JF.PLACEHOLDER, feed_contract=JF.contract(url, True) if initials else JF.contract(url),
                 feed_initials=initials, feed_initials_label=JF.INITIALS_LABEL if asks else "",
                 feed_initials_tip=JF.INITIALS_TIP if asks else "",
                 feed_live=live, feed_live_label=JF.LIVE_LABEL, feed_live_tip=JF.LIVE_TIP,
                 feed_live_note=JF.LIVE_NOTE if on and live and kind != "err" else "",
                 feed_overlay_tip=JF.OVERLAY_TIP,
                 feed_no_votes=JF.no_votes(label) if hasattr(JF, "no_votes") else "")       # PAD-2755
        self._feed_published()

    def _title_feed_changed(self, label):
        self._publish_feed_title()
        self.title_changed(label)

    def title_changed(self, label):
        """Another tab wrote in title *label*'s mode folder: its page here reads it again (the Write list too)."""
        for mine, refresh in [v[2:] for v in self.TITLE_STORES.values()]:
            if label and getattr(self, mine, None) == label:   # the Modes tab's build / stick read it too
                try:
                    getattr(self, refresh)()
                except Exception:                           # noqa: BLE001 - the Modes tab catches up when shown
                    pass

    @rpc
    def set_score_feed_live(self, on):
        """PAD-1575: tick or untick "Also during the game": the events while a game is played posted too."""
        from ...core import history_log
        tf = self._title_feed()                              # PAD-2101: a JJP or Spooky game's, kept with its modes
        if tf:
            _JF, label = tf
            if _JF.title_refusal(label):
                return False
            _JF.save_live(label, bool(on))
            self._say("score feed: %s" % ("the events while a game is played are posted too" if on
                                          else "only each game's final scores are posted"))
            self._title_feed_changed(label)
            return True
        from ...plugins.stern import score_feed as _SF
        project = self.project()
        if not project:
            return False
        was = _SF.save_live(project, bool(on))
        history_log.record(project, [h for h in (history_log.diff_scalar(
            "modes  score feed during the game", "on" if was else "off", "on" if on else "off"),) if h])
        self._say("score feed: %s" % ("the events while a game is played are posted too, from the next Write" if on
                                      else "only each game's final scores are posted, from the next Write"))
        self._publish_feed(project)
        return True

    @rpc
    def save_feed_overlay(self):
        """PAD-1575: copy the sample overlay (a small server and an OBS browser-source page) into a folder the owner
        picks."""
        import os
        from ...plugins.stern import score_feed as _SF
        folder = self.window.ask_folder("score_feed_overlay", "Pick a folder for the sample score overlay")
        if not folder:
            return False
        dest = os.path.join(folder, "score_feed_overlay")
        try:
            _SF.save_overlay(dest)
        except OSError as e:
            self._say("score feed: the sample overlay could not be saved in %s: %s" % (dest, e))
            return False
        self._say("score feed: the sample overlay is in %s - README.md there says how to run it" % dest)
        return True

    @rpc
    def save_score_relay(self):
        """PAD-2575: write the relay program for a Spike 1 or SAM machine's score feed, with the project's address in it, into a
        folder the owner picks."""
        import os
        _S1, project = self._project_feed(), self.project()
        if not hasattr(_S1, "save_relay"):
            return False
        url = _S1.own(project)[1] if project else ""
        why = _S1.url_problem(url)
        if why:
            self._say("score feed: the relay program is not saved until the address is right: %s" % why)
            return False
        folder = self.window.ask_folder("score_relay", "Pick a folder for the relay program")
        if not folder:
            return False
        dest = os.path.join(folder, "score_relay")
        try:
            _S1.save_relay(dest, url)
        except (OSError, ValueError) as e:
            self._say("score feed: the relay program could not be saved in %s: %s" % (dest, e))
            return False
        self._say("score feed: the relay program is in %s. README.md there has the parts, the wiring and the steps." % dest)
        return True

    @rpc
    def set_score_feed_initials(self, on):
        """PAD-2645: tick or untick "Ask players for their initials" (Spike 1 and Jersey Jack)."""
        from ...core import history_log
        tf = self._title_feed()                              # a JJP game's, kept with its modes
        if tf:
            _JF, label = tf
            if not hasattr(_JF, "save_initials") or _JF.title_refusal(label):
                return False
            _JF.save_initials(label, bool(on))
            self._say("score feed: %s" % ("players are asked for their initials after each game" if on
                                          else "scores are sent without asking"))
            self._title_feed_changed(label)
            return True
        _SF, project = self._project_feed(), self.project()
        if not project or not hasattr(_SF, "save_initials"):
            return False
        was = _SF.save_initials(project, bool(on))
        history_log.record(project, [h for h in (history_log.diff_scalar(
            "modes  score feed asks for initials", "on" if was else "off", "on" if on else "off"),) if h])
        self._say("score feed: %s" % ("players are asked for their initials after each game, from the next Write" if on
                                      else "scores are sent without asking, from the next Write"))
        self._publish_feed(project)
        return True

    @rpc
    def set_score_feed_sound(self, kind, choice=""):
        """PAD-2695: what a sound of the Spike 1 initials pages is: ``""`` the game's own, ``"none"``, or ``"file"``, which
        asks for a sound file (or a video, for its sound)."""
        from ...core import history_log
        from ...plugins.stern import coop_play as _CP, spike1_initials_sounds as _IS
        _SF, project = self._project_feed(), self.project()
        if kind not in _IS.ROWS or self._title_feed() or not project or not hasattr(_SF, "PAGES"):
            return False
        label = _IS.ROWS[kind][0].lower()

        def now():
            return _IS.names(project).get(kind) or {"": "as it comes", _IS.NONE: "no sound"}[_IS.choices(project)[kind]]
        was, source = now(), "" if choice != _IS.NONE else _IS.NONE
        if choice == "file":
            source = self.window.ask_open("modes_file", "Choose the sound for the initials pages: %s" % label,
                                          [("Sounds", " ".join("*" + e for e in _CP.SOUND_EXTS)),
                                           ("A video's sound", " ".join("*" + e for e in _CP.VIDEO_EXTS))])
            if not source:
                return False
        try:
            _IS.choose(project, kind, source)
        except _IS.SoundError as e:
            self._say("score feed: %s" % e)
            return False
        history_log.record(project, [h for h in (history_log.diff_scalar(
            "modes  score feed initials, %s" % label, was, now()),) if h])
        self._say("score feed: initials pages, %s: %s, from the next Write" % (label, now()))
        self._publish_feed(project)
        return True

    @rpc
    def set_score_feed_lights(self, field, value):
        """PAD-2700: the playfield lights of the Spike 1 initials pages, and a Jersey Jack game's (PAD-2816): the "effect",
        its "color" ("#rrggbb") or its "speed"."""
        from ...core import history_log, initials_lights as _L
        tf = self._title_feed()
        if tf:
            JF, label = tf
            if field not in _L.FIELDS or not hasattr(JF, "save_initials_lights"):
                return False
            try:
                JF.save_initials_lights(label, field, value)
            except _L.LightsError as e:
                self._say("score feed: %s" % e)
                return False
            self._say("score feed: initials, %s: %s, once it is on the machine" % (
                _L.FIELDS[field], _L.shown(JF.initials_lights(label), field)))
            self._title_feed_changed(label)
            return True
        from ...plugins.stern import spike1_initials_lights as _IL
        _SF, project = self._project_feed(), self.project()
        if field not in _IL.FIELDS or not project or not hasattr(_SF, "PAGES"):
            return False
        was = _IL.shown(project, field)
        try:
            _IL.choose(project, field, value)
        except _IL.LightsError as e:
            self._say("score feed: %s" % e)
            return False
        now = _IL.shown(project, field)
        history_log.record(project, [h for h in (history_log.diff_scalar(
            "modes  score feed initials, %s" % _IL.FIELDS[field], was, now),) if h])
        self._say("score feed: initials pages, %s: %s, from the next Write" % (_IL.FIELDS[field], now))
        self._publish_feed(project)
        return True

    @rpc
    def set_score_feed(self, on, url=None):
        """Tick or untick the score feed for this project, or (*url*) change where it posts (PAD-1204)."""
        from ...core import history_log
        tf = self._title_feed()                              # PAD-2101: a JJP or Spooky game's, kept with its modes
        if tf:
            _JF, label = tf
            if on and _JF.title_refusal(label):
                return False
            _JF.save(label, bool(on), url)
            now_on, now_url = _JF.load(label)
            why = _JF.url_problem(now_url)
            self._say("score feed: %s" % ("off" if not now_on else "posting to %s once it is on the machine" % now_url
                                          if not why else "not sent until the address is right: %s" % why))
            self._title_feed_changed(label)
            return True
        from ...plugins.stern import score_feed as _SF
        project = self.project()
        if not project:
            return False
        was_on, was_url = _SF.save(project, bool(on), url)
        now_on, now_url = _SF.own(project)
        hist = [h for h in (
            history_log.diff_scalar("modes  score feed", "on" if was_on else "off", "on" if now_on else "off"),
            history_log.diff_scalar("modes  score feed address", was_url or "(none)", now_url or "(none)"))
            if h]
        history_log.record(project, hist)
        why = _SF.url_problem(now_url)
        serial = getattr(self._project_feed(), "SERIAL", False)     # PAD-2575: the address is the relay's
        self._say("score feed: %s" % ("not on the card" if not now_on
                                      else "the card gets it at the next Write" if serial
                                      else "the card gets it at the next Write (posting to %s)" % now_url if not why
                                      else "not on the card until the address is right: %s" % why))
        self._publish_feed(project)
        return True

    #: PAD-1033: a handicap for each player (plugins/stern/handicap.py): the game's own settings read easier or harder
    #: while that player is up. It runs on the mode runtime and, like the operator's own settings, keeps the card on
    #: Insider Connected
    HAND_TIP = (
        "Each player picks a handicap from -3 (hardest) to +3 (easiest) at their first ball: the top of the screen "
        "shows P1 HANDICAP 0, the left flipper button makes it harder, the right easier, and the ball's first score "
        "takes it. 0 is the game's own settings. A level makes the game's own settings (ball save time, how hard its "
        "modes and multiballs are to light) easier or harder for that player only, the way the operator could in the "
        "service menu, so the card stays on Insider Connected. Levels... shows what each level changes, and each "
        "can be set to any value the game's own setting offers. The service menu gets a HANDICAP row, Off to start "
        "with: set it On to play with handicaps. Write puts it on the card.")

    def _publish_handicap(self, project):
        """PAD-1033: the Handicap per player tick, and under it what each level does, or in red why this game cannot
        have it."""
        from ...plugins.stern import handicap as _HC
        prof = _HC.project_title(project) if project else None
        on = bool(project) and _HC.load(project)
        note, kind = "", ""
        why = _HC.title_refusal(prof) if project else ""
        if on:
            if why:
                note, kind = why, "err"
            else:
                note = _HC.NOTE
        self.set(hand_shown=bool(project) and (on or not why), hand_on=on, hand_note=note, hand_note_kind=kind)
        self._publish_difficulty(project)                    # PAD-2061: the game difficulty, on the same page

    @rpc
    def handicap_levels_refresh(self):
        """PAD-1033: the Levels dialog's rows, worked out of the project's card's game program (cached)."""
        from ...plugins.stern import handicap as _HC
        project = self.project()
        why, fx = _HC.project_facts(project) if project else (_HC.NO_CARD, None)
        custom = _HC.load_custom(project) if project else {}
        grid = _HC.grid(fx, custom) if fx else []
        said = _HC.describe_levels(_HC.levels_from(fx, custom)) if fx else []
        self.set(hand_levels={"why": why, "grid": grid, "levels": list(reversed(_HC.LEVEL_KEYS)),
                              "said": [{"level": "%+d" % lv, "words": "; ".join(words) or "the game's own"}
                                       for lv, words in reversed(said)],
                              "changed": sum(len(v) for v in custom.values())})
        return True

    @rpc
    def handicap_cell(self, level, name, value):
        """PAD-1033: one cell of the Levels dialog: *value* "" the app's own, "own" the game's own, else a number in
        the setting's range (DoomWalrus666: "customize the settings per handicap level within the scope of what the
        game difficulty settings already offers")."""
        from ...core import history_log
        from ...plugins.stern import handicap as _HC
        project = self.project()
        if not project or level not in _HC.LEVEL_KEYS or not name:
            return False
        was = (_HC.load_custom(project).get(level) or {}).get(name)
        v = None if value in ("", None) else _HC.OWN if value == _HC.OWN else int(value)
        _HC.save_custom(project, level, name, v)
        hist = history_log.diff_scalar("modes  handicap %s %s" % (level, name), "app's" if was is None else str(was),
                                       "app's" if v is None else str(v))
        history_log.record(project, [hist] if hist else [])
        return self.handicap_levels_refresh()

    @rpc
    def handicap_defaults(self):
        """PAD-1033: every level as the app worked it out again."""
        from ...core import history_log
        from ...plugins.stern import handicap as _HC
        project = self.project()
        if not project:
            return False
        _HC.save_custom(project, None, None, None)
        hist = history_log.diff_scalar("modes  handicap levels", "customized", "the app's")
        history_log.record(project, [hist] if hist else [])
        return self.handicap_levels_refresh()

    @rpc
    def set_handicap(self, on):
        """Tick or untick a handicap for each player for this project (PAD-1033)."""
        from ...core import history_log
        from ...plugins.stern import handicap as _HC
        project = self.project()
        if not project:
            return False
        was = _HC.save(project, bool(on))
        hist = history_log.diff_scalar("modes  handicap per player", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("handicap per player: %s" % ("the card gets it at the next Write" if on else "not on the card"))
        self._publish_handicap(project)
        return True

    #: PAD-2061: the game difficulty, one preset for every player (plugins/stern/handicap.py's presets)
    DIFF_TIP = (
        "Sets how hard the game is for every player: Very Easy, Easy, Medium, Hard or Extra Hard. Each preset changes "
        "the game's own settings, such as the ball save time and how hard its modes are to light. Medium is the "
        "game's own settings. Presets... shows what each preset changes, and you can set any of them yourself. The "
        "service menu gets a GAME DIFFICULTY row, Medium by default. A player's handicap goes on top of it. Write "
        "puts it on the card.")

    def _publish_difficulty(self, project):
        """PAD-2061: the Game difficulty tick, and under it what it does on the card, or in red why this game cannot
        have it."""
        from ...plugins.stern import handicap as _HC
        prof = _HC.project_title(project) if project else None
        on = bool(project) and _HC.load_difficulty(project)
        why = _HC.title_refusal(prof) if project else ""
        note, kind = ((why, "err") if why else (_HC.DIFF_NOTE, "")) if on else ("", "")
        self.set(diff_shown=bool(project) and (on or not why), diff_on=on, diff_note=note, diff_note_kind=kind)

    @rpc
    def difficulty_presets_refresh(self):
        """PAD-2061: the Presets dialog's rows, as the Levels dialog's, a column a preset (Very Easy first)."""
        from ...plugins.stern import handicap as _HC
        project = self.project()
        why, fx = _HC.project_facts(project) if project else (_HC.NO_CARD, None)
        custom = _HC.load_diff_custom(project) if project else {}
        said = _HC.describe_presets(_HC.presets_from(fx, custom)) if fx else []
        self.set(diff_levels={"why": why, "grid": _HC.diff_grid(fx, custom) if fx else [],
                              "levels": list(_HC.DIFF_KEYS), "labels": list(_HC.DIFF_NAMES),
                              "said": [{"level": name, "words": "; ".join(words) or "the game's own settings"}
                                       for name, words in said],
                              "changed": sum(len(v) for v in custom.values())})
        return True

    @rpc
    def difficulty_cell(self, preset, name, value):
        """PAD-2061: one cell of the Presets dialog (DoomWalrus666: "User should also be able to manually determine
        their own settings values"): *value* "" the app's own, "own" the game's own, else a number in range."""
        from ...core import history_log
        from ...plugins.stern import handicap as _HC
        project = self.project()
        if not project or preset not in _HC.DIFF_KEYS or not name:
            return False
        was = (_HC.load_diff_custom(project).get(preset) or {}).get(name)
        v = None if value in ("", None) else _HC.OWN if value == _HC.OWN else int(value)
        _HC.save_diff_custom(project, preset, name, v)
        hist = history_log.diff_scalar("modes  difficulty %s %s" % (preset, name), "app's" if was is None else str(was),
                                       "app's" if v is None else str(v))
        history_log.record(project, [hist] if hist else [])
        return self.difficulty_presets_refresh()

    @rpc
    def difficulty_defaults(self):
        """PAD-2061: every preset as the app worked it out again."""
        from ...core import history_log
        from ...plugins.stern import handicap as _HC
        project = self.project()
        if not project:
            return False
        _HC.save_diff_custom(project, None, None, None)
        hist = history_log.diff_scalar("modes  difficulty presets", "customized", "the app's")
        history_log.record(project, [hist] if hist else [])
        return self.difficulty_presets_refresh()

    @rpc
    def set_difficulty(self, on):
        """Tick or untick the game difficulty presets for this project (PAD-2061)."""
        from ...core import history_log
        from ...plugins.stern import handicap as _HC
        project = self.project()
        if not project:
            return False
        was = _HC.save_difficulty(project, bool(on))
        hist = history_log.diff_scalar("modes  game difficulty", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("game difficulty: %s" % ("the card gets it at the next Write" if on else "not on the card"))
        self._publish_difficulty(project)
        return True

    # PAD-1589: color-blind insert colors and spoken scores (plugins/stern/accessibility.py), on the Play options tab
    LAMPC_TIP = (
        "Changes the colors of the playfield inserts. Pick what each of the game's colors shows as. Inserts that "
        "can't show every color stay as they are, and so do the colors in your own modes. Write puts it on the card.")
    CVD_TIP = (
        "For players with color blindness. The game tells its shots apart by the colors of its RGB inserts, and red, "
        "orange, yellow and green look alike to a player with red-green color blindness (yellow and orange, blue and "
        "purple to one with blue-yellow). The preset moves every color the game lights onto one that stays apart for "
        "that player, keeping red, white and every insert's brightness as they are. An insert with one fixed color "
        "keeps it. See it first in the Modes tab's Light shows (Color-blind) or the emulator's playfield window. The "
        "service menu gets a COLOR BLIND row (0 Off, 1 red-green, 2 blue-yellow) starting on this preset. Write puts "
        "it on the card.")
    SPK_TIP = (
        "For low-vision players. At the end of each ball the machine says the player and their score (\"player two, "
        "one million two hundred thousand five hundred\"), and holding the left flipper button for two seconds in "
        "attract says each player's last score. The numbers are spoken in this computer's own voice when you Write. "
        "The service menu gets a SPOKEN SCORES row, Off to start with: set it On to hear the scores.")

    CAP_TIP = (                                         # PAD-2337
        "Shows each callout's words on the game's screen while it plays, for players who can't hear them. Adds a "
        "CAPTIONS row to the operator menu, Off by default, and rows for how they look and whether they come up word "
        "by word. "
        "The words are the ones Transcribe found. Write puts them on the card.")

    @staticmethod
    def _cvd_presets():
        from ...plugins.stern import accessibility as _AC
        return [{"key": k, "name": _AC.PRESETS[k][1]} for k in _AC.PRESET_ORDER]

    def _publish_access(self, project):
        """PAD-1589: the Color-blind insert colors and Spoken scores ticks, and under each what it does on the card,
        or in red why this game (or this computer) cannot have it."""
        from ...plugins.stern import accessibility as _AC
        from ...plugins.stern import handicap as _HC
        prof = _HC.project_title(project) if project else None
        preset = _AC.preset_of(project) if project else _AC.DEFAULT_PRESET
        c_on = bool(project) and bool(_AC.load_cvd(project))
        s_on = bool(project) and _AC.load_spoken(project)
        c_why = _AC.title_refusal(prof, "cvd") if project else ""
        s_why = _AC.title_refusal(prof, "spoken") if project else ""
        c_note, c_kind = "", ""
        if c_on:
            c_note, c_kind = (c_why, "err") if c_why else (
                "On the card: the game's RGB inserts in %s colors; COLOR BLIND in the service menu switches them."
                % _AC.PRESETS[preset][1].lower(), "")
        s_note, s_kind = "", ""
        if s_on:
            kind, how = _AC.voice()
            s_note, s_kind = ((s_why, "err") if s_why else (how, "err") if not kind else (
                "On the card, spoken in %s: SPOKEN SCORES in the service menu, Off to start with.%s" % (
                    how, "" if _AC.flipper_hold_ok(prof) else " On this game they are said at each ball's end only "
                    "(not on the left flipper button in attract)."), ""))
        mine = _AC.lamp_colours(project) if project else {"on": False, "map": {}}        # PAD-2609
        l_why = _AC.title_refusal(prof, "colors") if project else ""
        l_note = "" if not mine["on"] else l_why or (
            "Nothing is changed yet. Pick a color below." if not mine["map"] else
            "While COLOR BLIND is on in the service menu, the machine shows the color-blind colors instead of these."
            if c_on and not c_why else "")
        self.set(lampc_shown=bool(project) and (mine["on"] or not l_why), lampc_on=mine["on"], lampc_map=mine["map"],
                 lampc_note=l_note, lampc_note_kind="err" if mine["on"] and l_why else "", lampc_project=project or "")
        self.set(cvd_shown=bool(project) and (c_on or not c_why), cvd_on=c_on, cvd_preset=preset,
                 cvd_note=c_note, cvd_note_kind=c_kind,
                 spk_shown=bool(project) and (s_on or not s_why), spk_on=s_on, spk_note=s_note, spk_note_kind=s_kind)
        self._publish_captions(project, prof)

    def _publish_captions(self, project, prof):
        """PAD-2337: the Captions tick, and under it how many callouts have words or why there are none to show."""
        from ...plugins.stern import accessibility as _AC
        from ...plugins.stern import captions as _CAP
        on = bool(project) and _AC.load_captions(project)
        why = _AC.title_refusal(prof, "captions") if project else ""
        shown = bool(project) and (on or not why)
        words = len(_CAP.callouts(project)) if shown else 0
        # parity: dispatch, Spike 3's Write reads the sounds' keys off the card, so its project needs none
        keys = prof is None or not _AC.is_spike3(prof)
        no = shown and (why or _CAP.refusal(project, keys=keys))
        note = no or ("%s callout%s words." % ("{:,}".format(words), " has" if words == 1 else "s have")
                      if words else "")
        self.set(cap_shown=shown, cap_on=on, cap_note=note, cap_note_kind="err" if no and on else "",
                 cap_words=bool(words) and not why)
        self._publish_caption_look(project)

    def _publish_caption_look(self, project):
        """PAD-2410: the choices picked for how the captions look (on its own: a pick there changes nothing else)."""
        from ...plugins.stern import accessibility as _AC
        look = _AC.caption_look(project)
        self.set(cap_look=look, cap_look_own=any(n != _AC.CAPTION_LOOK[k]["default"] for k, n in look.items()))

    def _keep_lamp_colours(self, on, picks):
        from ...core import history_log
        from ...core import lamp_colours as LC
        from ...plugins.stern import accessibility as _AC
        project = self.project()
        if not project:
            return False
        was = _AC.save_lamp_colours(project, on, picks)
        now = _AC.lamp_colours(project)
        said = lambda m, k: m["map"].get(k, "the game's own")       # noqa: E731
        hist = [history_log.diff_scalar("play options  lamp colors", "on" if was["on"] else "off", "on" if now["on"] else "off")]
        hist += [history_log.diff_scalar("play options  lamp color %s" % k, said(was, k), said(now, k)) for k in LC.COLOURS]
        history_log.record(project, [h for h in hist if h])
        self._publish_access(project)
        return True

    @rpc
    def set_lamp_colours(self, on):
        """PAD-2609: tick or untick the project's own lamp colors; the picks are kept while it is unticked."""
        from ...plugins.stern import accessibility as _AC
        ok = self._keep_lamp_colours(bool(on), _AC.lamp_colours(self.project())["map"])
        if ok:
            self._say("lamp colors: %s" % ("the card gets them at the next Write" if on else "not on the card"))
        return ok

    @rpc
    def set_lamp_colour(self, key, colour=None):
        """PAD-2609: what one of the game's colors shows as ("#rrggbb"), or None for the game's own."""
        from ...plugins.stern import accessibility as _AC
        mine = _AC.lamp_colours(self.project())
        return self._keep_lamp_colours(mine["on"], dict(mine["map"], **{str(key): colour}))

    @rpc
    def reset_lamp_colours(self):
        """PAD-2609: every color the game's own again."""
        from ...plugins.stern import accessibility as _AC
        return self._keep_lamp_colours(_AC.lamp_colours(self.project())["on"], {})

    @rpc
    def lamp_playfield(self):
        """PAD-2609: :meth:`blocks_playfield` for the open project's own title (no mode need be shown)."""
        from ...plugins.stern import handicap as _HC
        project = self.project()
        return self._playfield_of(_HC.project_title(project) if project else None)

    @rpc
    def set_colour_blind(self, on, preset=None):
        """Tick or untick color-blind insert colors for this project, *preset* the one the card starts on
        (PAD-1589)."""
        from ...core import history_log
        from ...plugins.stern import accessibility as _AC
        project = self.project()
        if not project:
            return False
        was = _AC.save_cvd(project, bool(on), preset)
        now = _AC.preset_of(project)
        hist = [h for h in (history_log.diff_scalar("play options  color-blind insert colors", "on" if was["on"]
                                                    else "off", "on" if on else "off"),
                            history_log.diff_scalar("play options  color-blind preset", was["preset"], now)) if h]
        history_log.record(project, hist)
        self._say("color-blind insert colors: %s" % ("the card gets them at the next Write" if on else "not on the card"))
        self._publish_access(project)
        return True

    # PAD-1792: the recorded games a mode ran in (core/game_timeline.games_with_mode), opened on the Network tab
    @rpc
    def recorded_games(self, name):
        from ...core import game_timeline
        try:
            return game_timeline.games_with_mode(name)
        except Exception:                               # noqa: BLE001 - an empty list, never an error on the page
            return []

    @rpc
    def open_recorded_game(self, mid, file, name=None):
        net = self.window.service("network")
        if net is None:
            return False
        net.open_sub("care")                            # PAD-2273: the recorded games are on Machine care
        return net.timeline_open(mid, file, focus=name)

    @rpc
    def set_captions(self, on):
        """Tick or untick captions for this project (PAD-2337)."""
        from ...core import history_log
        from ...plugins.stern import accessibility as _AC
        project = self.project()
        if not project:
            return False
        was = _AC.save_captions(project, bool(on))
        hist = history_log.diff_scalar("play options  captions", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("captions: %s" % ("the card gets them at the next Write" if on else "not on the card"))
        self._publish_access(project)
        return True

    @rpc
    def set_caption_look(self, key, value):
        """Choice *value* (from 0) for one part of how the captions look, by its name in CAPTION_LOOK (PAD-2410)."""
        from ...plugins.stern import accessibility as _AC
        spec = _AC.CAPTION_LOOK.get(key)
        if spec is None or not 0 <= int(value) < len(spec["choices"]):
            return False
        return self._keep_caption_look({key: int(value)})

    @rpc
    def reset_caption_look(self):
        """The captions back to how they look out of the box (PAD-2410)."""
        from ...plugins.stern import accessibility as _AC
        return self._keep_caption_look({k: v["default"] for k, v in _AC.CAPTION_LOOK.items()})

    def _keep_caption_look(self, look):
        from ...core import history_log
        from ...plugins.stern import accessibility as _AC
        project = self.project()
        if not project:
            return False
        was = _AC.save_caption_look(project, look)
        now = _AC.caption_look(project)
        hist, said = [], []
        for k, v in _AC.CAPTION_LOOK.items():
            line = history_log.diff_scalar("play options  caption %s" % v["name"].lower(),
                                           v["choices"][was[k]][0].lower(), v["choices"][now[k]][0].lower())
            if line:
                hist.append(line)
                said.append("%s %s" % (v["name"].lower(), v["choices"][now[k]][0].lower()))
        history_log.record(project, hist)
        if said:
            self._say("captions: %s at the next Write" % ", ".join(said))
        self._publish_caption_look(project)
        return True

    @rpc
    def caption_words(self):
        """The callouts and their words for Check the words, each with its file to listen to (PAD-2337)."""
        from ...plugins.stern import captions as _CAP
        project = self.project()
        rows = _CAP.word_list(project) if project else []
        for r in rows:
            path = os.path.join(project, *r["rel"].split("/"))
            r["path"] = path if os.path.isfile(path) else ""
        return rows

    def _cap_row(self, idx):
        from ...plugins.stern import captions as _CAP
        project = self.project()
        return _CAP.callouts(project).get(int(idx)) if project else None

    def _cap_picked(self):
        from ...plugins.stern import accessibility as _AC
        return _AC.caption_look(self.project())

    @rpc
    def save_caption_words(self, idx, text):
        """Keep the words typed for one callout, or confirm the ones it has. The Audio tab renames the sound after
        them when it has the project open; ``True`` when they were saved (PAD-2337)."""
        from ...core import history_log
        from ...plugins.stern import captions as _CAP
        project = self.project()
        was = _CAP.callouts(project).get(int(idx)) if project else None
        if was is None:
            return False
        text = " ".join(str(text or "").split())
        audio = self.window.service("audio")
        if text and text != was["text"] and audio is not None:
            audio.words_typed(was["rel"], text)
        try:
            ok = _CAP.save_words(project, int(idx), text)
        except (OSError, ValueError) as e:
            self._say("captions: the words could not be saved (%s)" % e)
            return False
        hist = history_log.diff_scalar("caption  %s" % was["rel"], was["text"], text)
        history_log.record(project, [hist] if hist else [])
        self._publish_access(project)
        return ok

    @rpc
    def set_spoken_scores(self, on):
        """Tick or untick spoken scores for this project (PAD-1589)."""
        from ...core import history_log
        from ...plugins.stern import accessibility as _AC
        project = self.project()
        if not project:
            return False
        was = _AC.save_spoken(project, bool(on))
        hist = history_log.diff_scalar("play options  spoken scores", "on" if was else "off", "on" if on else "off")
        history_log.record(project, [hist] if hist else [])
        self._say("spoken scores: %s" % ("the card gets them at the next Write" if on else "not on the card"))
        self._publish_access(project)
        return True

    def _no_modes_words(self):
        """The empty editor's sentence: what to press, for the shown title."""
        p = self._profile
        if p is None:
            text = "No modes of your own yet."
        else:
            text = "No modes yet. Start from an example, or make a blank one."
        if self._game_changeable_ids():
            text += (" The game's own modes are listed under yours: pick one to see and change "
                     "its timers and awards.")
        return text

    def _show_cap(self, project, n):
        if not project:
            text = ""
        elif n >= MP.MAX_MODES:
            text = ("%d of %d modes: delete one to add another. Modes made of blocks or "
                    "written in C are not counted." % (n, MP.MAX_MODES))
        else:
            text = ""                       # the head says "N modes"
        n_blocks = sum(1 for slug, _n in self._code_list if BM.is_blocks(project, slug))
        self.set(cap_text=text, n_form=n, n_code=len(self._code_list) - n_blocks, n_blocks=n_blocks)
        self._publish_examples()

    def _publish_examples(self):
        """The Examples menu for the CARD's title: one starter mode, TARGET RUSH, on every title (as a form mode and
        in blocks), nothing with no title. PAD-691 (David: "we don't need game-specific demo modes like this committed
        to the app"): no title has examples of its own, and none is in C."""
        p = self._profile
        items = [{"name": name, "code": False, "disabled": bool(self._at_cap)}
                 for name, _s in (MP.examples_for(p) if p is not None else ())]
        # PAD-675 (David: the modes converted from C to blocks "don't look normal like what a human would program"):
        # the one blocks example is TARGET RUSH on this card's own shots, on every game
        blocks = [{"name": BM.BASIC_EXAMPLE, "about": BM.BASIC_ABOUT, "lost": [], "based_on": False}] \
            if p is not None else []
        ex_ok = bool(self._ex_ok and not self._no_port)
        self.set(examples=items, blocks_examples=blocks, new_ok=bool(self._new_ok and not self._no_port), ex_ok=ex_ok,
                 ex_tip="" if ex_ok else (self._no_port or MP.NO_PROJECT_HELP))

    _new_ok = False
    _ex_ok = False
    _ready = False
    _problems = ()

    def _row_chip(self, slug, spec):
        """The list's mark for one form mode, ``(chip, tip)``: the page that holds what
        stops it being built as it would be (retargeted to the card's title the way opening
        it would; the design's "Show •"), "to fix" when no page does, else nothing."""
        if self._no_port or not self._open_project and not self.project():
            return "", ""
        project = self._open_project or self.project()
        try:
            if self._card_bound and self._profile is not None:
                spec, dropped = MP.retarget(spec, self._profile)
                if dropped:
                    # the open mode's own words (_note_retarget_in_status)
                    return "to fix", ("Ready to build once saved: open it, and any edit "
                                      "saves it. Until then its file is unchanged, and a "
                                      "build refuses it.")
            problems = MP.validate(spec, MP.mode_folder(project, slug))
            if self._is_own_challenge(spec):                # PAD-615 round 3: a twin, or past the menu's room
                problems += self._own_challenge_problems().get(slug, [])
        except Exception:                                   # noqa: BLE001
            return "", ""
        if not problems:
            return "", ""
        return fix_chip(problems), "To fix before it can be built: " + " ".join(problems)

    # -- video modes (PAD-1659): listed here, made and played on the Video modes tab --------------
    def _video_rows(self):
        """A row per ``<project>/modes/<slug>/video_mode.json``, after the person's other modes."""
        from ...core.video_mode import document as VD
        project = self.project()
        if not project:
            return []
        base = os.path.join(project, "modes")
        try:
            names = sorted(os.listdir(base))
        except OSError:
            return []
        rows = []
        # PAD-1672: a title a video mode cannot play on says so on the row (Write and Try it refuse it there)
        prof = self._shown or self._profile
        cannot = prof.why_not("video") if prof is not None and hasattr(prof, "why_not") else ""
        for slug in names:
            path = os.path.join(base, slug, VD.FILE_NAME)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    title = (json.load(f) or {}).get("title") or slug
                chip, tip = "", "A video mode: a short game on the screen while the ball is held. Opens on the Video modes tab."
            except (OSError, ValueError, AttributeError):
                title, chip, tip = slug, "to fix", "Its video_mode.json does not load. Opens on the Video modes tab."
            if cannot and not chip:
                chip, tip = "not on this game", ("Not on this game: %s Write and Try it refuse a project with it for "
                                                 "this card. Opens on the Video modes tab." % cannot)
            rows.append({"slug": slug, "kind": "video", "name": str(title), "chip": chip, "chip_tip": tip,
                         "video": True, "warn": bool(chip)})
        return rows

    def _open_video_mode(self, slug):
        vm = self.window.service("vmodes")
        if vm is None or not self.project():
            return False
        self._save_if_edited()
        vm.use_stern()                 # PAD-1674: the editor may have been on a JJP title's
        vm.refresh()
        vm.select(slug)
        self.window.select_tab("vmodes")
        return True

    @rpc
    def new_video_mode(self, name, starter=None, look=None):
        """The New mode wizard's Video mode way: a new video mode in this project, empty or a copy of one of the
        starter games (``starter``, PAD-1670), opened on the Video modes tab (where its pictures come in and Play
        plays it)."""
        if not self.project():
            self._tryit_note(MP.NO_PROJECT_HELP)
            return None
        if not name or not str(name).strip():
            return None
        vm = self.window.service("vmodes")
        if vm is None:
            return None
        self._save_if_edited()
        vm.use_stern()
        vm.refresh()
        slug = vm.new_mode(str(name).strip(), None, starter or None, look or None)   # look: PAD-1757
        self._publish_rows()
        self.window.select_tab("vmodes")
        return slug

    def _publish_rows(self):
        rows = []
        for slug in self._slugs:
            spec = self._found.get(slug)
            if slug == self._slug and self._spec is not None:
                name = self._spec.name
                if self._no_port:
                    chip, tip = "", ""
                elif self._ready:
                    chip, tip = "ready", "Ready to build."
                else:
                    chip = fix_chip(self._problems) if self._problems else "to fix"
                    tip = self.get("status") or ""
            else:
                name = spec.name if spec is not None else slug
                chip, tip = self._row_chip(slug, spec) if spec is not None else ("", "")
            rows.append({"slug": slug, "kind": "form", "name": name, "chip": chip,
                         "chip_tip": tip})
        from ...plugins.stern import video_mode_build as VMB
        for slug, name in self._code_list:
            if VMB.is_video(self.project(), slug):  # PAD-1660: a built video mode is its video row, not a second one
                continue
            chip, tip = "", ""
            try:                                   # item 161: a code mode that rewrites one of the game's rules
                from ...plugins.stern import stock_rewrite as SW
                port = self._remap_port()[0] if self.project() else ""
                tip = SW.describe_suffix(self.project(), slug, port or None).strip(" -")
                chip = "rewrite" if tip else ""
            except Exception:                      # noqa: BLE001 - the list must never fail on a chip
                chip, tip = "", ""
            rows.append({"slug": slug, "kind": "code", "name": name, "chip": chip,
                         "chip_tip": tip, "blocks": BM.is_blocks(self.project(), slug)})
        rows.extend(self._video_rows())
        rows = NO.by_name(rows, lambda r: r["name"])     # PAD-2265: by the name shown, not the folder's (a rename keeps the folder)
        sel = ({"slug": str(self._game_mode), "kind": "game"} if self._game_mode is not None else
               {"slug": self._code_slug, "kind": "code"} if self._code_slug else
               {"slug": self._slug, "kind": "form"} if self._slug else None)
        self.set(rows=rows, sel=sel, game_rows=self._game_rows(),
                 mode_groups=MG.load(MP.modes_dir(self.project())) if self.project() else [])

    @rpc
    def list_group(self, op, args=None):
        """PAD-2264: a change to the list's folders (core.mode_groups.act): ``set``, ``remove`` or ``move``.
        Only the list changes: the modes and their order on the card stay as they are."""
        res = MG.act(MP.modes_dir(self.project()) if self.project() else "", op, args)
        self.set(mode_groups=res["groups"])
        return res

    @rpc
    def select(self, slug, kind="form"):
        """A row of the list was picked: one of the person's modes (``form``), a code mode
        (``code``), a video mode (``video``: it opens on the Video modes tab) or one of the
        game's own modes (``game``, ``slug`` its id)."""
        if kind == "video":
            return self._open_video_mode(slug)
        if kind == "game":
            try:
                mode_id = int(slug)
            except (TypeError, ValueError):
                return False
            if mode_id not in self._game_ids():
                return False
            if self._game_mode == mode_id:
                return True
            self._save_if_edited()
            self._show_game_mode(mode_id)
            return True
        if kind == "code":
            if self._code_slug == slug:
                return True
            self._save_if_edited()
            self._show_code(slug)
            return True
        if slug == self._slug and self._code_slug is None and self._game_mode is None:
            return True
        self._save_if_edited()
        found = dict(MP.list_modes(self.project())[0])
        if slug in found:
            self._code_slug = None
            self._game_mode = None
            self._open(slug, found[slug])
        return True

    @rpc
    def refresh_now(self):
        self._save_if_edited()
        self._refresh_all()
        return True

    # ------------------------------------------------------------------
    # the form <-> the spec
    # ------------------------------------------------------------------
    def _publish_form(self):
        self.set(form=dict(self.f), shots_on=[n for n in self._shot_names if n in self._shots_on],
                 end_shots_on=[n for n in self._shot_names if n in self._end_shots],   # PAD-314
                 block_on=sorted(self._block_on),                                       # PAD-363
                 keep_on=sorted(self._keep_on),                                         # PAD-398
                 done_on=sorted(self._done_on),                                         # PAD-747
                 awards=dict(self._shot_awards))

    def _open(self, slug, spec):
        spec = self._retarget_for_title(spec)
        self._slug, self._spec = slug, spec
        self._code_slug = None
        self._game_mode = None
        self._open_project = self.project()
        self._loading = True
        try:
            f = self.f
            for key in ("name", "start_shot", "screen_title", "panel_color", "title_color",
                        "clip", "clip_title", "clip_when", "light_color", "light_on_raw",
                        "light_off_raw", "select_title"):
                f[key] = str(getattr(spec, key) or "")
            for key in ("start_count", "seconds", "award"):
                try:
                    f[key] = str(int(getattr(spec, key)))
                except (TypeError, ValueError):
                    f[key] = str(getattr(spec, key))
            try:
                f["clip_seconds"] = "%g" % float(spec.clip_seconds)
            except (TypeError, ValueError):
                f["clip_seconds"] = str(spec.clip_seconds)
            for key in ("screen", "countdown", "lights"):
                f[key] = bool(getattr(spec, key))
            f["art_mode"] = "file" if spec.screen_art else "panel"
            f["end_mode"] = "file" if spec.end_sound else "game"
            f["advanced"] = bool(spec.light_on_raw or spec.light_off_raw)
            self._shots_on = {n for n in self._shot_names if n in spec.scoring_shots}
            self._open_own_sounds(spec)
            self._open_starts(spec)
            f["stack"] = bool(getattr(spec, "stack", True))
            self._open_game_modes(spec)                     # PAD-363
            f["layer"] = bool(getattr(spec, "layer", False))   # PAD-1401
            f["layer_priority"] = str(getattr(spec, "layer_priority", MP.LAYER_PRIORITY))
            f["layer_pause"] = bool(getattr(spec, "layer_pause", False))
            f["layer_shots"] = bool(getattr(spec, "layer_shots", False))
            f["inside"] = str(getattr(spec, "inside", "") or "")
            self._open_multiball(spec)
            self._open_advanced(spec)
            self._open_trigger(spec)
            self._open_display_lights(spec)
            self._open_wizard(spec)                         # PAD-436
            self._open_more_to_start(slug, spec)
        finally:
            self._loading = False
        self._publish_form()
        self._set_editor_state(True)
        self._dirty = False
        self.set(save_state="saved", code=None, game_mode=None,
                 screen_laid_out=self._laid_out(spec))
        self._publish_notes(slug)
        self._after_change()

    def collect(self):
        """The form as a ModeSpec (the one being edited, updated in place)."""
        spec = self._spec
        if spec is None:
            return None

        def num(key, cast=int):
            try:
                return cast(str(self.f[key]).replace(",", "").strip())
            except ValueError:
                return 0

        for key in ("name", "start_shot", "screen_title", "panel_color", "title_color", "clip",
                    "clip_title", "clip_when", "light_color", "light_on_raw", "light_off_raw", "select_title"):
            setattr(spec, key, self.f[key])
        spec.start_count, spec.seconds, spec.award = num("start_count"), num("seconds"), num("award")
        spec.clip_seconds = num("clip_seconds", float)
        for key in ("screen", "countdown", "lights"):
            setattr(spec, key, bool(self.f[key]))
        spec.scoring_shots = [n for n in self._shot_names if n in self._shots_on]
        if self.f["art_mode"] != "file":
            spec.screen_art = ""
        if self.f["end_mode"] != "file":
            spec.end_sound = ""
        if not self.f["advanced"]:
            spec.light_on_raw = spec.light_off_raw = ""
        self._collect_own_sounds(spec)
        spec.starts, spec.cooldown = self._form_starts()
        spec.stack = bool(self.f["stack"])
        self._collect_game_modes(spec)                      # PAD-363
        spec.layer = bool(self.f["layer"]) and spec.game_modes != "own_game"   # PAD-1401
        try:
            spec.layer_priority = max(0, min(255, int(str(self.f["layer_priority"]).strip())))
        except ValueError:
            spec.layer_priority = MP.LAYER_PRIORITY
        spec.layer_pause = bool(self.f["layer_pause"]) and spec.layer
        spec.layer_shots = bool(self.f["layer_shots"]) and spec.layer
        spec.inside = str(self.f["inside"] or "").strip() if spec.layer else ""
        self._collect_multiball(spec)
        self._collect_advanced(spec)
        self._collect_trigger(spec)
        self._collect_display_lights(spec)
        self._collect_wizard(spec)                          # PAD-436
        self._collect_more_to_start(spec)
        return spec

    # -- one edit from the page (a Tk variable's trace) ---------------------------------
    def _edit(self, key, value):
        if key not in self.f:
            return False
        if key in _BOOL_FIELDS:
            value = bool(value)
        else:
            value = "" if value is None else str(value)
        if self.f.get(key) == value:
            # the page re-sends a field on blur; a Tk entry wrote its variable only when the
            # text changed, and only an EDIT is saved (item 148)
            return False
        self.f[key] = value
        self._publish_form()
        if key in ("award_ladder", "end_shot", "clip_both"):
            self._params_raw.pop(key, None)       # a control the user sets forgets its raw value
        if key in ("starts_policy", "starts_count", "cooldown"):
            self._show_starts_words()
        self._changed()
        return True

    def _edit_shot(self, name, on):
        if name not in self._shot_names or (name in self._shots_on) == bool(on):
            return False
        if on:
            self._shots_on.add(name)
        else:
            self._shots_on.discard(name)
        self._publish_form()
        self._changed()
        return True

    def _edit_end_shot(self, name, on):
        """PAD-314: a tick under Ends on > and sooner, on > (these shots)."""
        if name not in self._shot_names or (name in self._end_shots) == bool(on):
            return False
        if on:
            self._end_shots.add(name)
        else:
            self._end_shots.discard(name)
        self._publish_form()
        self._changed()
        return True

    # -- PAD-363: the game's own modes while it runs --------------------------------------
    def _code_game_modes(self, spec):
        """A code mode's assets file, in words: what it does about the game's own modes."""
        if getattr(spec, "game_modes", "block") == "give_way":
            return "they may start, and one starting ends this one"
        p = self._title()
        names = {i: n for i, n, _on in getattr(p, "game_modes", ())} if p is not None else {}
        if not names:
            return "they wait while it runs where the game lets them (this game: none can be held off yet)"
        ids = [i for i in (spec.block_modes or []) if i in names] if isinstance(spec.block_modes, list) else []
        ids = ids or [i for i, _n, on in p.game_modes if on]
        if not ids:
            return "none is held off: list them in its assets file's block_modes (the ids: %s)" % ", ".join(
                "%d %s" % (i, n) for i, n in sorted(names.items())[:40])
        out = "these cannot start while it runs: " + ", ".join(names[i] for i in sorted(ids))
        rules = [n for _i, n in getattr(p, "game_rules", ())]                     # PAD-398
        if rules:
            keep = [r for r in (getattr(spec, "keep_rules", None) or []) if r in rules]
            out += ("; the game's features see no shots while it runs" if not keep else
                    "; the game's features see no shots while it runs but " + ", ".join(keep))
        return out

    def _title(self):
        return self._shown or self._profile

    def _open_game_modes(self, spec):
        """"While it runs, the game's own modes": stack / give_way / block, and the ticks under block - its
        own list, or the port's checked defaults when it has none (what the runtime would hold off)."""
        gm = getattr(spec, "game_modes", "block")
        self.f["game_modes"] = gm if gm in MP.GAME_MODES else "block"
        p = self._title()
        have = {i for i, _n, _on in getattr(p, "game_modes", ())} if p is not None else set()
        ids = spec.block_modes if isinstance(spec.block_modes, list) else []
        self._block_on = ({i for i in ids if i in have} if ids
                          else {i for i, _n, on in getattr(p, "game_modes", ()) if on} if p is not None else set())
        self._block_touched = False
        rules = {name for _n, name in getattr(p, "game_rules", ())} if p is not None else set()   # PAD-398
        keep = spec.keep_rules if isinstance(getattr(spec, "keep_rules", None), list) else []
        self._keep_on = {r for r in keep if r in rules}

    def _collect_game_modes(self, spec):
        spec.game_modes = self.f["game_modes"] if self.f["game_modes"] in MP.GAME_MODES else "block"
        if self._block_touched:                 # untouched: the file's own list (or the defaults) stays
            spec.block_modes = sorted(self._block_on)
        spec.keep_rules = sorted(self._keep_on)  # PAD-398

    def _edit_keep(self, name, on):
        """PAD-398: a tick under "keep counting": one of the title's features (its rules), by name."""
        p = self._title()
        if p is None or name not in {n for _i, n in getattr(p, "game_rules", ())} or (name in self._keep_on) == bool(on):
            return False
        if on:
            self._keep_on.add(name)
        else:
            self._keep_on.discard(name)
        self._publish_form()
        self._changed()
        return True

    def _done_defaults(self, p):
        """PAD-747: the ticks a mode starting on the game's modes completed opens with: the game's modes the app names a
        start of (its main modes), else every one whose completion it sees."""
        have = [i for i, _n in getattr(p, "done_modes", ()) or ()] if p is not None else []
        main = [i for i in have if i < MP.DONE_EXTRA]
        return set(main or have)

    def _edit_done(self, key, on):
        """PAD-747: a tick under Starts on > the player completing: one of the title's modes, by id. The last one stays."""
        p = self._title()
        try:
            i = int(key)
        except ValueError:
            return False
        if p is None or i not in {j for j, _n in getattr(p, "done_modes", ()) or ()} or (i in self._done_on) == bool(on):
            return False
        if not on and self._done_on == {i}:
            return False
        if on:
            self._done_on.add(i)
        else:
            self._done_on.discard(i)
        self._publish_form()
        self._changed()
        return True

    def _edit_block(self, key, on):
        """A tick under "hold these off": one of the title's modes, by id."""
        p = self._title()
        try:
            i = int(key)
        except ValueError:
            return False
        if p is None or i not in {j for j, _n, _on in p.game_modes} or (i in self._block_on) == bool(on):
            return False
        if not on and self._block_on == {i}:
            return False                        # PAD-398: the last tick stays (none saved = every one, again)
        if on:
            self._block_on.add(i)
        else:
            self._block_on.discard(i)
        self._block_touched = True
        self._publish_form()
        self._changed()
        return True

    def _edit_award(self, name, text):
        if name not in self._shot_awards or self._shot_awards[name] == text:
            return False
        self._shot_awards[name] = text
        self._publish_form()
        self._changed()
        return True

    @rpc
    def set_shots(self, names):
        """All / None over the shots that score (one edit)."""
        want = {n for n in (names or []) if n in self._shot_names}
        if want == self._shots_on:
            return False
        self._shots_on = want
        self._publish_form()
        self._changed()
        return True

    def _changed(self):
        if self._loading or self._spec is None:
            return
        self._dirty = True
        self.set(save_state="editing")
        if self._save_job is not None:
            self.ctx.loop.after_cancel(self._save_job)
        self._save_job = self.ctx.loop.after(SAVE_DELAY_MS, self.save_now)

    def save_now(self):
        """Save the mode being edited, now. Called by the debounce and before switching."""
        if self._save_job is not None:
            try:
                self.ctx.loop.after_cancel(self._save_job)
            except Exception:                               # noqa: BLE001
                pass
        self._save_job = None
        project = self._open_project
        if not project or not os.path.isdir(project) or self._slug is None or self._spec is None:
            return
        if self._no_port:
            return                          # item 148: shown read-only, nothing to save
        spec = self.collect()
        MP.save(project, self._slug, spec)
        self._dirty = False
        self.set(save_state="saved")
        if self._retarget_note:
            self._retarget_saved = self._slug
        self._found[self._slug] = spec
        self._after_change()
        self._tryit_saved(project, self._slug, spec)

    def _save_if_edited(self):
        if self._dirty:
            self.save_now()
        elif self._save_job is not None:
            self.ctx.loop.after_cancel(self._save_job)
            self._save_job = None

    def _after_change(self):
        spec = self.collect()
        folder = (MP.mode_folder(self._open_project, self._slug)
                  if self._open_project and self._slug else None)
        problems = MP.validate(spec, folder) if spec else []
        if spec is not None:                      # PAD-227: a mode it waits for that is not here
            problems += MP.after_problems([(self._slug, spec)] + self._other_modes()).get(self._slug, [])
        if spec is not None and self._is_own_challenge(spec):     # PAD-615 round 3: the menu's room, its names
            problems += self._own_challenge_problems(form=(self._slug, spec)).get(self._slug, [])
        status = ("Ready to build." if not problems
                  else "To fix before it can be built: " + " ".join(problems))
        self._problems = list(problems)
        # buildable as it is on disk: no problem, and not a retargeted mode whose file a
        # build refuses until an edit saves it (a moved callout alone refuses nothing)
        self._ready = bool(spec is not None and not problems and not (
            self._retarget_note and self._retarget_refuses
            and self._retarget_saved != self._slug))
        labels = {
            "art": spec.screen_art and "Picture: %s" % spec.screen_art or "",
            "clip": spec.clip == "file" and spec.clip_file and "Video: %s" % spec.clip_file or "",
            "sound": self._end_sound_words(spec),
            "clip2": self._clip2_file and "Video: %s" % self._clip2_file or "",
            "film": FCD.describe(spec) or "Nothing cut from a video yet.",
        }
        for attr, _mv, _w, _s in self._OWN_SOUNDS:
            name = getattr(spec, attr)
            labels[attr] = name and "Sound: %s" % name or ""
        files = {}
        if folder:
            for key, name in (("art", spec.screen_art), ("clip", spec.clip_file),
                              ("end", spec.end_sound), ("sound_start", spec.sound_start),
                              ("sound_shot", spec.sound_shot), ("music", spec.music),
                              ("clip2", self._clip2_file)):
                path = os.path.join(folder, name) if name else ""
                files[key] = path if path and os.path.isfile(path) else ""
        self.set(status=status, labels=labels, files=files, folder=folder or "",
                 own_modes=self._own_modes_state(spec, folder),                  # PAD-1637
                 ready=bool(self._ready and not self._no_port),
                 fix_pages=[] if self._no_port else problem_pages(problems))
        self._update_preview(spec, folder)
        self._note_no_port_in_status()
        self._note_retarget_in_status()
        self._publish_rows()

    _OWN_MODE_WORDS = {"sound_start": "When it starts", "sound_shot": "On a scoring shot",
                       "music": "Music underneath", "sound_end": "When time is up"}

    def _own_modes_state(self, spec, folder):
        """PAD-1637: the Sounds page's By music mode grid: ``{"modes": [{"m", "name"}], "rows": [{"key", "label",
        "plain", "files": {"<m>": name}}], "off"}`` - a row per own sound the title carries (the end call only where
        it rides a carrier), a column per music mode 2.. (the Audio tab's names; modes 2 to 4 at least)."""
        from ...plugins.stern import mode_write as _MW
        from ...plugins.stern import service_menu as _SvM
        from ...plugins.stern import sound_modes as _SMo
        project = self._open_project
        if spec is None or not project:
            return {"modes": [], "rows": [], "off": ""}
        smodes = _SMo.load(project)
        top = min(MP.OWN_MODE_MAX, max(4, smodes.count, len(smodes.names)))
        prof = self._shown or self._profile
        keys = list(_MW.carried_keys(prof)) if prof is not None else list(_MW.CARRIED_SOUNDS)
        have = {}
        for key, m, name in MP.own_mode_files(spec):
            if folder and os.path.isfile(os.path.join(folder, name)):
                have.setdefault(key, {})[str(m)] = name
        rows = [{"key": k, "label": self._OWN_MODE_WORDS.get(k, k),
                 "plain": getattr(spec, "end_sound" if k == "sound_end" else k, "") or "",
                 "files": have.get(k, {})} for k in MP.OWN_MODE_KEYS if k in keys]
        off = ""
        try:
            if "music_mode" in _SvM.off_keys(project):
                off = ("MUSIC MODE is not ticked on the Service menu tab, so a Write leaves these out and each sound "
                       "plays its own. Tick its row there to put them on the card.")
        except Exception:                               # noqa: BLE001 - unreadable: say nothing
            pass
        return {"modes": [{"m": m, "name": smodes.name(m)} for m in range(2, top + 1)], "rows": rows, "off": off}

    @rpc
    def choose_own_mode(self, key, mode, clear=False):
        """PAD-1637: a cell of the Sounds page's By music mode grid: the mode's own sound *key* (sound_start,
        sound_shot, music, sound_end) for music mode *mode* (2..), a WAV copied into the mode's folder; *clear* takes
        it off (that music mode plays the plain one)."""
        if self._spec is None or not self.get("editor_on"):
            return None
        key, mode = str(key), int(mode)
        if key not in MP.OWN_MODE_KEYS or not 2 <= mode <= MP.OWN_MODE_MAX:
            return None
        words = self._OWN_MODE_WORDS.get(key, key).lower()
        folder = MP.mode_folder(self._open_project, self._slug) if self._open_project and self._slug else ""
        old = ((self._spec.sound_modes or {}).get(key) or {}).get(str(mode), "")
        if clear:
            MP.set_own_mode_file(self._spec, key, mode, "")
            if old and folder:
                try:
                    os.remove(os.path.join(folder, old))
                except OSError:
                    pass
            self._say("%s: %s in music mode %d plays the plain sound again" % (self._spec.name, words, mode))
        else:
            path = self.window.ask_open("modes_file", "Choose the sound %s in music mode %d" % (words, mode),
                                        [("WAV sounds", "*.wav")])
            if not path:
                return None
            name = self._copy_in(path, MP.own_mode_file_name(key, mode, os.path.splitext(path)[1].lower()))
            MP.set_own_mode_file(self._spec, key, mode, name)
            self._say("%s: copied %s into the mode's folder for %s in music mode %d"
                      % (self._spec.name, os.path.basename(path), words, mode))
        self.save_now()
        self._after_change()
        return True

    def _end_sound_words(self, spec):
        if spec is None or not spec.end_sound:
            return ""
        carried = None
        project = self._open_project
        if project and self._slug:
            try:
                from ...plugins.stern import mode_write as MW
                modes = [(slug, spec if slug == self._slug else s)
                         for slug, s in MP.list_modes(project)[0]]
                if self._slug not in dict(modes):
                    modes.append((self._slug, spec))
                carried = MW.choose_end_sound(project, modes, (True, ""),
                                              log=lambda *a, **k: None)
            except Exception:                               # noqa: BLE001
                carried = None
        if carried is None or carried.get("slug") == self._slug:
            return "Sound: %s (put on the card by Write)" % spec.end_sound
        return ("Sound: %s (not on the card: a card carries one end sound, and %s's is it)"
                % (spec.end_sound, carried.get("name") or carried.get("slug")))

    def _tmpdir(self):
        if not self._tmp or not os.path.isdir(self._tmp):
            self._tmp = pad_temp.mkdtemp(prefix="pad-modes-")
        return self._tmp

    def _update_preview(self, spec, folder):
        """The screen's thumbnail: the generated panel or the picture, as a PNG the page
        shows (the Tk tab's 360x120 thumbnail, drawn at twice that for sharp screens)."""
        old = self._preview_path
        try:
            from PIL import Image
            if not spec.screen:
                self.set(preview=None)
                self._preview_path = ""
                return
            if spec.screen_art and folder and os.path.isfile(os.path.join(folder, spec.screen_art)):
                arr = MA.load_art(os.path.join(folder, spec.screen_art))
            else:
                arr = MA.panel_art(spec.screen_title or spec.name, spec.panel_color, spec.title_color)
            img = Image.fromarray(arr)
            img.thumbnail((720, 240))
            self._preview_rev += 1
            path = os.path.join(self._tmpdir(), "preview-%d.png" % self._preview_rev)
            img.save(path)
            self._preview_path = path
            self.set(preview={"path": path, "w": img.width, "h": img.height})
        except (ValueError, OSError, ImportError):
            self._preview_path = ""
            self.set(preview={"path": "", "text": "(no preview)"})
        if old and old != self._preview_path:
            try:
                os.remove(old)
            except OSError:
                pass

    # -- the parts of the form (the Tk tab's _open_* / _collect_* pairs) ----------------
    def _open_own_sounds(self, spec):
        for attr, mode_var, _words, _stem in self._OWN_SOUNDS:
            self.f[mode_var] = "file" if getattr(spec, attr) else "none"
        try:
            self.f["sound_shot_every"] = str(max(1, int(spec.sound_shot_every or 1)))
        except (TypeError, ValueError):
            self.f["sound_shot_every"] = str(spec.sound_shot_every)

    def _collect_own_sounds(self, spec):
        for attr, mode_var, _words, _stem in self._OWN_SOUNDS:
            if self.f[mode_var] != "file":
                setattr(spec, attr, "")
        try:
            spec.sound_shot_every = int(str(self.f["sound_shot_every"]).strip())
        except ValueError:
            spec.sound_shot_every = 0

    def _form_starts(self):
        policy = self.f["starts_policy"]
        if policy == "count":
            text = str(self.f["starts_count"]).strip()
            starts = int(text) if text.isdigit() else text
        else:
            starts = policy
        text = str(self.f["cooldown"]).strip()
        cooldown = int(text) if text.isdigit() else (text or 0)
        return starts, cooldown

    def _show_starts_words(self):
        starts, cooldown = self._form_starts()
        self.set(starts_words=MP.starts_words(MP.ModeSpec(starts=starts, cooldown=cooldown)))

    def _open_starts(self, spec):
        starts = spec.starts
        if isinstance(starts, int) and not isinstance(starts, bool):
            self.f["starts_policy"] = "count"
            self.f["starts_count"] = str(starts)
        else:
            self.f["starts_policy"] = starts if starts in MP.STARTS_POLICIES else "unlimited"
        self.f["cooldown"] = str(spec.cooldown)
        self._show_starts_words()

    # item 167: a multiball of the mode's own
    def _open_multiball(self, spec):
        f = self.f
        f["multiball"] = bool(getattr(spec, "multiball", False))
        for key in ("balls", "ball_save", "add_ball_max"):
            try:
                f[key] = str(int(getattr(spec, key)))
            except (TypeError, ValueError):
                f[key] = str(getattr(spec, key))
        shot = getattr(spec, "add_ball_shot", "") or ""
        f["add_ball_shot"] = shot if shot else self.BALL_NONE
        # PAD-225: a ball save when it starts; the seconds stay shown (10) while it is off
        save = MP._int_or_none(getattr(spec, "start_ball_save", 0))
        f["start_save"] = bool(save)
        f["start_save_s"] = str(save) if save else str(getattr(spec, "start_ball_save", "") or "10")
        shot = getattr(spec, "multiball_on_shot", "") or ""        # PAD-228
        f["mb_on_shot"] = shot if shot else self.MB_ON_START
        # PAD-381: the magnet, in seconds on the form (ms in the mode); the seconds stay shown (2) while off
        ms = MP._int_or_none(getattr(spec, "magnet_ms", 0))
        f["magnet"] = bool(ms)
        f["magnet_s"] = "%g" % (ms / 1000.0) if ms else "2"
        ms = MP._int_or_none(getattr(spec, "scoop_hold_ms", 0))   # PAD-381: the scoop, the same way
        f["scoop"] = bool(ms)
        f["scoop_s"] = "%g" % (ms / 1000.0) if ms else "3"
        f["shield"] = getattr(spec, "shield", False) is True                       # PAD-392
        floor = MP._int_or_none(getattr(spec, "building_floor", 0))               # PAD-589
        f["building_floor"] = MP.BUILDING_FLOORS.get(floor, self.BUILDING_NONE)
        shot = getattr(spec, "building_shot", "")
        f["building_shot"] = shot if isinstance(shot, str) and shot else self.MB_ON_START
        self._load_shakes(f, spec)                                                 # PAD-414
        self._load_toys(f, spec)                                                   # PAD-2074
        self._load_online(f, spec)                                                 # PAD-1479
        # PAD-381: the other mechanisms, one row each in the profile's held_coils order
        rows = {r[0]: r for r in (getattr(spec, "coil_holds", None) or []) if r}
        held = list(getattr(self._shown or self._profile, "held_coils", ()) or ())
        for i in range(self.COIL_ROWS):
            row = rows.get(held[i][0]) if i < len(held) else None
            ms = MP._int_or_none(row[1]) if row and len(row) > 1 else 0
            f["coil_on_%d" % i] = bool(row)
            f["coil_s_%d" % i] = "%g" % (ms / 1000.0) if ms else "2"
            f["coil_when_%d" % i] = (row[2] if row and len(row) > 2 and row[2] else self.MB_ON_START)
            f["coil_wait_%d" % i] = bool(row and len(row) > 3 and row[3])                    # PAD-621

    def _collect_multiball(self, spec):
        def number(text):
            t = str(text).replace(",", "").strip()
            try:
                return int(t)
            except ValueError:
                return t

        spec.multiball = bool(self.f["multiball"])
        spec.balls = number(self.f["balls"])
        spec.ball_save = number(self.f["ball_save"])
        spec.add_ball_max = number(self.f["add_ball_max"])
        shot = str(self.f["add_ball_shot"]).strip()
        spec.add_ball_shot = "" if shot == self.BALL_NONE else shot
        spec.start_ball_save = number(self.f["start_save_s"]) if self.f["start_save"] else 0   # PAD-225
        shot = str(self.f["mb_on_shot"]).strip()                  # PAD-228
        spec.multiball_on_shot = "" if shot == self.MB_ON_START else shot
        spec.magnet_ms = self._magnet_ms(self.f["magnet_s"]) if self.f["magnet"] else 0   # PAD-381
        spec.scoop_hold_ms = self._magnet_ms(self.f["scoop_s"]) if self.f["scoop"] else 0  # PAD-381
        spec.shield = bool(self.f["shield"])                                                 # PAD-392
        spec.building_floor = {lab: n for n, lab in MP.BUILDING_FLOORS.items()}.get(          # PAD-589
            str(self.f["building_floor"]).strip(), 0)
        shot = str(self.f["building_shot"]).strip()
        spec.building_shot = "" if not spec.building_floor or shot == self.MB_ON_START else shot
        spec.shakes = self._collect_shakes()                                                 # PAD-414
        spec.toy_moves = self._collect_toys()                                                # PAD-2074
        spec.online = self._collect_online()                                                 # PAD-1479
        held = list(getattr(self._shown or self._profile, "held_coils", ()) or ())      # PAD-381
        spec.coil_holds = []
        for i, (name, _label) in enumerate(held[:self.COIL_ROWS]):
            if self.f["coil_on_%d" % i]:
                when = str(self.f["coil_when_%d" % i]).strip()
                row = [name, self._magnet_ms(self.f["coil_s_%d" % i]), "" if when == self.MB_ON_START else when]
                if self.f["coil_wait_%d" % i]:
                    row.append(True)            # PAD-621: its clock waits while it holds
                spec.coil_holds.append(row)

    #: PAD-414: the form's shake choices of the mode's own, by strength (MP.SHAKE_STRENGTHS); one of the game's
    #: shakes is "game:<name>"
    _SHAKE_OWN = {v: k for k, v in MP.SHAKE_STRENGTHS.items()}

    @staticmethod
    def _shake_default(p, when):
        """PAD-474: what an unticked shake row offers on title ``p``: the form's default (Godzilla's hard start,
        jackpot hit, soft end) when the game has it, else the nearest it does have - its hardest or softest
        strength, its first shake on a hit."""
        own = [w for k, w in MP.SHAKE_STRENGTHS.items() if MP.shake_max_ms(p, k)]
        games = ["game:" + n for n, _l in getattr(p, "shakes", ()) or ()]
        what = _DEFAULTS["shake_what_" + when]
        if not own or what in own + games:
            return what
        if when == "shot" and games:
            return games[0]
        return own[-1] if when == "end" else own[0]

    def _load_online(self, f, spec):
        """PAD-1479: the first online count of each kind (start, shot, won, end) onto the form's four rows."""
        rows = {}
        for r in (getattr(spec, "online", None) or []):
            if isinstance(r, (list, tuple)) and len(r) == 4 and r[0] in MP.ONLINE_WHEN and r[0] not in rows:
                rows[r[0]] = r
        for when in MP.ONLINE_WHEN:
            row = rows.get(when)
            f["online_on_" + when] = row is not None
            f["online_count_" + when] = str(row[1]) if row else _DEFAULTS["online_count_" + when]
            f["online_n_" + when] = str(row[2]) if row else _DEFAULTS["online_n_" + when]
            if when == "shot":
                f["online_shot"] = (row[3] or "") if row else ""

    def _collect_online(self):
        """PAD-1479: the form's ticked online count rows as the mode's ``online``."""
        out = []
        for when in MP.ONLINE_WHEN:
            if not self.f["online_on_" + when]:
                continue
            t = str(self.f["online_n_" + when]).replace(",", "").strip()
            n = int(t) if t.isdigit() else t                  # validate_online names what is not a number
            out.append([when, str(self.f["online_count_" + when]).strip(), n,
                        str(self.f["online_shot"]).strip() if when == "shot" else ""])
        return out

    def _load_shakes(self, f, spec):
        """PAD-414: the first shake of each kind (start, shot, end) onto the form's three rows."""
        rows = [r for r in (getattr(spec, "shakes", None) or []) if isinstance(r, (list, tuple)) and len(r) == 4]
        p = self._shown or self._profile
        for when in MP.SHAKE_WHEN:
            row = next((r for r in rows if r[0] == when), None)
            f["shake_on_" + when] = row is not None
            if row is None:
                f["shake_what_" + when] = self._shake_default(p, when)
                continue
            what, strength = row[1], row[2]
            if isinstance(what, str):
                f["shake_what_" + when] = "game:" + what
            else:
                f["shake_what_" + when] = MP.SHAKE_STRENGTHS.get(strength, str(strength))
                ms = MP._int_or_none(what)
                f["shake_s_" + when] = "%g" % (ms / 1000.0) if ms else str(what)
            if when == "shot":
                f["shake_shot"] = row[3] or ""

    def _mode_toy(self):
        """PAD-2074: the first toy any mode may move on the shown title, as ``(name, label, actions)``, or None."""
        toys = getattr(self._shown or self._profile, "mode_toys", ()) or ()
        return toys[0] if toys else None

    def _load_toys(self, f, spec):
        """PAD-2074: the mode's first move of the toy as it starts and its first on a shot onto the form's two rows."""
        toy = self._mode_toy()
        rows = [r for r in (getattr(spec, "toy_moves", None) or [])
                if isinstance(r, (list, tuple)) and len(r) == 4 and toy and r[0] == toy[0]]
        for when in ("start", "shot"):
            row = next((r for r in rows if r[2] == when), None)
            f["toy_on_" + when] = row is not None
            f["toy_move_" + when] = row[1] if row else (list(toy[2])[0 if when == "start" else -1] if toy else "")
            if when == "shot":
                f["toy_shot"] = (row[3] or "") if row else ""

    def _collect_toys(self):
        """PAD-2074: the form's ticked toy rows as the mode's ``toy_moves``."""
        toy = self._mode_toy()
        if toy is None:
            return []
        out = []
        for when in ("start", "shot"):
            if self.f["toy_on_" + when]:
                out.append([toy[0], str(self.f["toy_move_" + when]).strip(), when,
                            str(self.f["toy_shot"]).strip() if when == "shot" else ""])
        return out

    def _collect_shakes(self):
        """PAD-414: the form's ticked shake rows as the mode's ``shakes``."""
        out = []
        for when in MP.SHAKE_WHEN:
            if not self.f["shake_on_" + when]:
                continue
            what = str(self.f["shake_what_" + when]).strip()
            shot = str(self.f["shake_shot"]).strip() if when == "shot" else ""
            if what.startswith("game:"):
                out.append([when, what[len("game:"):], 0, shot])
            else:
                out.append([when, self._magnet_ms(self.f["shake_s_" + when]), self._SHAKE_OWN.get(what, what), shot])
        return out

    @staticmethod
    def _magnet_ms(text):
        """PAD-381: the form's seconds (2, 1.5) as the mode's whole ms - the magnet's and the scoop's; what
        does not read as a number is kept as typed, so validate_magnet / validate_scoop names it."""
        t = str(text).replace(",", "").strip()
        try:
            return int(round(float(t) * 1000))
        except ValueError:
            return t

    def _open_display_lights(self, spec):
        colour = spec.light_shots if isinstance(spec.light_shots, str) else ""
        self.f["light_shots_on"] = bool(colour)
        self.f["light_shots_color"] = colour or "#ff6000"
        words = dict(self._LIGHT_PATTERN_WORDS)
        self.f["light_shots_pattern"] = words.get(spec.light_shots_pattern, spec.light_shots_pattern)
        self.f["priority"] = str(spec.priority)
        # PAD-418: the game's own light shows, by name; a name this title does not have is kept as typed, so
        # validate_shows names it
        for k in ("show_start", "show_end", "show_hit"):                                # PAD-642: and a hit's
            v = getattr(spec, k, "")
            self.f[k] = v if isinstance(v, str) and v else self.SHOW_NONE

    def _collect_display_lights(self, spec):
        keys = {w: k for k, w in self._LIGHT_PATTERN_WORDS}
        spec.light_shots = self.f["light_shots_color"] if self.f["light_shots_on"] else ""
        shown = self.f["light_shots_pattern"]
        spec.light_shots_pattern = keys.get(shown, shown)
        text = str(self.f["priority"]).strip()
        spec.priority = int(text) if text.isdigit() else (text or 0)
        for k in ("show_start", "show_end", "show_hit"):                                # PAD-418; PAD-642
            v = str(self.f[k]).strip()
            setattr(spec, k, "" if v in ("", self.SHOW_NONE) else v)

    # PAD-436: the game's own mini-wizard instead of a mode of its own; a name this title does not have is kept as
    # typed, so validate_wizard names it
    def _open_wizard(self, spec):
        v = getattr(spec, "game_wizard", "")
        self.f["game_wizard"] = v if isinstance(v, str) and v else self.WIZARD_NONE
        how = getattr(spec, "wizard_how", "light")
        self.f["wizard_how"] = how if how in MP.WIZARD_HOW else "light"

    def _collect_wizard(self, spec):
        v = str(self.f["game_wizard"]).strip()
        spec.game_wizard = "" if v in ("", self.WIZARD_NONE) else v
        spec.wizard_how = self.f["wizard_how"] if self.f["wizard_how"] in MP.WIZARD_HOW else "light"

    # PAD-227: more than one thing to meet before it starts
    @staticmethod
    def _is_own_challenge(spec):
        return MP.starts_on_challenge(spec) and MP._int_or_none(spec.challenge) == MP.CHALLENGE_NEW

    @staticmethod
    def _blocks_own_challenge(program):
        return any((s.get("hat") or {}).get("kind") == "challenge"
                   and (s.get("hat") or {}).get("challenge") == BM.CHALLENGE_NEW for s in program.get("scripts") or [])

    def _own_challenge_problems(self, form=None, blocks=None):
        """PAD-615 round 3: MP.own_challenge_problems over every mode of the project that is a new challenge of its
        own - the form modes as found, the blocks modes as saved - with the open one as it is now (``form`` or
        ``blocks``: ``(slug, spec or program)``)."""
        p = self._shown or self._profile
        room = int(getattr(p, "challenge_menu", 0) or 0) if p is not None else 0
        entries = []
        for slug, spec in (self._found or {}).items():
            if form and slug == form[0]:
                spec = form[1]
            if self._is_own_challenge(spec):
                entries.append((slug, spec.name.strip(), "the form mode %s" % spec.name.strip()))
        if form and form[0] not in (self._found or {}) and self._is_own_challenge(form[1]):
            entries.append((form[0], form[1].name.strip(), "the form mode %s" % form[1].name.strip()))
        project = self.project()
        for slug, name in (self._blocks_modes() if project else []):
            if blocks and slug == blocks[0]:
                program = blocks[1]
            else:
                try:
                    program = BM.load(project, slug)
                except (OSError, ValueError):
                    continue
            if self._blocks_own_challenge(program):
                title = str(program.get("name") or name).strip()
                entries.append((slug, title, "the blocks mode %s" % title))
        return MP.own_challenge_problems(entries, room)

    def _other_modes(self):
        """``[(slug, ModeSpec)]`` of the project's other form modes."""
        return [(slug, spec) for slug, spec in (self._found or {}).items() if slug != self._slug]

    def _open_more_to_start(self, slug, spec):
        f = self.f
        rows = spec.start_also if isinstance(spec.start_also, list) else []
        for i in range(self.ALSO_ROWS):
            row = rows[i] if i < len(rows) and isinstance(rows[i], (list, tuple)) and len(rows[i]) == 2 else None
            f["also_shot_%d" % i] = str(row[0]) if row else self.ALSO_NONE
            f["also_count_%d" % i] = str(row[1]) if row else "1"
        self._also_beyond = list(rows[self.ALSO_ROWS:])   # a hand-edited 3rd row is kept
        more = spec.start_or if isinstance(spec.start_or, list) else []   # PAD-518
        for i in range(MP.START_OR_MAX):
            f["start_or_%d" % i] = str(more[i]) if i < len(more) and more[i] else self.START_OR_NONE
        after = spec.after.strip() if isinstance(spec.after, str) else ""
        f["after_mode"] = after or self.AFTER_NONE
        f["after_when"] = spec.after_when if spec.after_when in MP.AFTER_WHEN else "game"
        self.set(other_modes=sorted({s.name.strip() for sl, s in self._found.items()
                                     if sl != slug and s.name.strip()}))
        # PAD-1401: a layer may run inside any of my other modes, form or blocks, by the name it runs under
        self.set(my_modes=sorted({s.name.strip() for sl, s in self._found.items() if sl != slug and s.name.strip()}
                                 | set(self._my_mode_names()), key=str.lower))

    def _collect_more_to_start(self, spec):
        rows = []
        for i in range(self.ALSO_ROWS):
            shot = str(self.f["also_shot_%d" % i]).strip()
            if not shot or shot == self.ALSO_NONE:
                continue
            text = str(self.f["also_count_%d" % i]).replace(",", "").strip()
            rows.append([shot, int(text) if text.isdigit() else text])
        spec.start_also = rows + list(self._also_beyond)
        more = [str(self.f["start_or_%d" % i]).strip() for i in range(MP.START_OR_MAX)]   # PAD-518
        spec.start_or = [s for s in more if s and s != self.START_OR_NONE]
        after = str(self.f["after_mode"]).strip()
        spec.after = "" if after == self.AFTER_NONE else after
        spec.after_when = self.f["after_when"]

    # item 147: what starts it and what ends it
    def _event_choices(self):
        """(label, name) for the events the shown title's port carries; none when no title
        is shown or its port names none (another title's events are never offered)."""
        p = self._shown or self._profile
        events = p.events if p is not None else ()
        return [(MP.EVENT_LABELS.get(n, n), n) for n in events or ()]

    def _open_trigger(self, spec):
        by_name = {n: label for label, n in self._event_choices()}
        by_name.update({n: label for n, label in MP.EVENT_LABELS.items() if n not in by_name})
        start = MP.starts_on_event(spec)
        self.f["starts_kind"] = ("event" if start else "sequence" if MP.starts_on_sequence(spec)
                                 else "battle" if MP.starts_on_battle(spec)
                                 else "challenge" if MP.starts_on_challenge(spec)
                                 else "game_mode" if MP.starts_on_place(spec)
                                 else "with_game" if MP.starts_on_with(spec)
                                 else "select" if MP.starts_on_select(spec)                  # PAD-2107
                                 else "completed" if MP.starts_on_done(spec) else "shot")
        roster = list(getattr(self._shown or self._profile, "roster", ()) or ())     # PAD-589: by its name
        slot = MP._int_or_none(getattr(spec, "roster_slot", -1))
        self.f["roster_slot"] = ((self.MORE_PREFIX + roster[slot] + "'s place" if getattr(spec, "roster_more", False)
                                  else roster[slot]) if slot is not None and 0 <= slot < len(roster) else "")   # PAD-707
        picks = list(getattr(self._shown or self._profile, "challenges", ()) or ())  # PAD-615: by its name
        n = MP._int_or_none(getattr(spec, "challenge", -1))
        self.f["challenge"] = (self.CHALLENGE_NEW if n == MP.CHALLENGE_NEW
                               else picks[n] if n is not None and 0 <= n < len(picks) else "")
        places = {i: nm for i, nm, _c in getattr(self._shown or self._profile, "places", ()) or ()}   # PAD-710
        n = MP._int_or_none(getattr(spec, "place_mode", -1))
        self.f["place_mode"] = places.get(n, "") if n is not None else ""
        follows = {i: nm for i, nm, _e in getattr(self._shown or self._profile, "follows", ()) or ()}   # PAD-1537
        n = MP._int_or_none(getattr(spec, "with_mode", -1))
        self.f["with_mode"] = follows.get(n, "") if n is not None else ""
        p = self._shown or self._profile                                                # PAD-747
        n = MP._int_or_none(getattr(spec, "done_count", 4))
        self.f["done_count"] = str(n if n is not None and n > 0 else 4)
        picked = getattr(spec, "done_modes", None)
        self._done_on = (set(MP.done_ids(spec, p)) if MP.starts_on_done(spec) and isinstance(picked, list) and picked
                         and p is not None else self._done_defaults(p))
        launch = MP._int_or_none(getattr(spec, "challenge_launch", 0)) or 0                # PAD-643
        self.f["challenge_launch"] = "player" if launch < 0 else "time" if launch > 0 else "clip"
        self.f["challenge_launch_s"] = str(max(1, min(60, launch // 1000))) if launch > 0 else "4"
        self.f["start_event"] = by_name.get(start, start or "")
        kind, name = MP.ends_on_parts(spec)
        self.f["ends_kind"] = kind if kind in ("drain", "clock", "event") else "drain"
        self.f["end_event"] = by_name.get(name, name or "")
        # PAD-314: the shots in order, one list each; a hand-edited 9th and beyond are kept
        seq = spec.start_sequence if isinstance(spec.start_sequence, list) else []
        for i in range(self.SEQ_ROWS):
            self.f["seq_shot_%d" % i] = str(seq[i]) if i < len(seq) else self.SEQ_NONE
        self._seq_beyond = list(seq[self.SEQ_ROWS:])
        self.f["seq_reset_any"] = bool(spec.sequence_reset_any)

    def _collect_trigger(self, spec):
        by_label = {label: n for n, label in MP.EVENT_LABELS.items()}
        by_label.update({label: n for label, n in self._event_choices()})

        def name_of(key):
            value = str(self.f[key]).strip()
            return by_label.get(value, value)

        if self.f["starts_kind"] == "event":
            spec.starts_on = ("event %s" % name_of("start_event")).strip()
        elif self.f["starts_kind"] == "sequence":        # PAD-314
            spec.starts_on = "sequence"
        elif self.f["starts_kind"] == "battle":          # PAD-589
            spec.starts_on = "battle"
        elif self.f["starts_kind"] == "challenge":       # PAD-615
            spec.starts_on = "challenge"
        elif self.f["starts_kind"] == "game_mode":       # PAD-710
            spec.starts_on = "game_mode"
        elif self.f["starts_kind"] == "completed":       # PAD-747
            spec.starts_on = "completed"
        elif self.f["starts_kind"] == "with_game":       # PAD-1537
            spec.starts_on = "with_game"
        elif self.f["starts_kind"] == "select":          # PAD-2107
            spec.starts_on = "select"
        else:
            spec.starts_on = "shot"
        roster = list(getattr(self._shown or self._profile, "roster", ()) or ())     # PAD-589
        name = str(self.f["roster_slot"]).strip()
        more = name.startswith(self.MORE_PREFIX) and name.endswith("'s place")      # PAD-707: a new monster on the screen
        if more:
            name = name[len(self.MORE_PREFIX):-len("'s place")]
        spec.roster_slot = roster.index(name) if spec.starts_on == "battle" and name in roster else -1
        spec.roster_more = bool(more and spec.roster_slot >= 0)
        picks = list(getattr(self._shown or self._profile, "challenges", ()) or ())  # PAD-615
        name = str(self.f["challenge"]).strip()
        spec.challenge = (MP.CHALLENGE_NEW if spec.starts_on == "challenge" and name == self.CHALLENGE_NEW
                          else picks.index(name) if spec.starts_on == "challenge" and name in picks else -1)
        by_name = {nm: i for i, nm, _c in getattr(self._shown or self._profile, "places", ()) or ()}   # PAD-710
        name = str(self.f["place_mode"]).strip()
        spec.place_mode = by_name.get(name, -1) if spec.starts_on == "game_mode" else -1
        by_name = {nm: i for i, nm, _e in getattr(self._shown or self._profile, "follows", ()) or ()}   # PAD-1537
        name = str(self.f["with_mode"]).strip()
        spec.with_mode = by_name.get(name, -1) if spec.starts_on == "with_game" else -1
        n = MP._int_or_none(self.f["done_count"])                                        # PAD-747
        spec.done_count = n if n is not None else 4
        spec.done_modes = sorted(self._done_on) if spec.starts_on == "completed" else []
        how = self.f["challenge_launch"]                                                    # PAD-643
        secs = MP._int_or_none(self.f["challenge_launch_s"])
        spec.challenge_launch = (-1 if how == "player" else max(1, min(60, secs or 4)) * 1000 if how == "time"
                                 else 0) if spec.starts_on == "challenge" else 0
        rows = [str(self.f["seq_shot_%d" % i]).strip() for i in range(self.SEQ_ROWS)]
        spec.start_sequence = [s for s in rows if s and s != self.SEQ_NONE] + list(self._seq_beyond)
        spec.sequence_reset_any = bool(self.f["seq_reset_any"])
        kind = self.f["ends_kind"]
        spec.ends_on = ("event %s" % name_of("end_event")).strip() if kind == "event" \
            else (kind or "drain")

    # item 141: every other parameter the runtime has
    def _open_advanced(self, spec):
        names = set(self._shot_names)

        def named(shot):
            return isinstance(shot, str) and shot in names

        raw = {}
        self._params_raw = {}
        if spec.award_ladder not in MP.AWARD_LADDERS:
            raw["award_ladder"] = spec.award_ladder
        self.f["award_ladder"] = spec.award_ladder if spec.award_ladder in MP.AWARD_LADDERS \
            else "rising"
        awards = spec.shot_award if isinstance(spec.shot_award, list) else []
        shown, self._params_kept_awards = {}, []
        for r in awards:
            if isinstance(r, (list, tuple)) and len(r) == 2 and named(r[0]) and r[0] not in shown:
                shown[r[0]] = r[1]
            else:
                self._params_kept_awards.append(r)
        self._shot_awards = {n: ("" if n not in shown else str(shown[n]))
                             for n in self._shot_names}
        # PAD-314: (no shot), (any shot that does not score), or (these shots) with the ticks below it;
        # a single name saved before the list form is a pick of one. A name the title lacks is kept
        # as it is (retarget dropped what it could) and validate names it.
        picks = MP.end_shot_list(spec)
        if spec.end_shot == MP.END_SHOT_OTHERS:
            self.f["end_shot"] = MP.END_SHOT_OTHERS
        elif isinstance(spec.end_shot, list) or picks:
            self.f["end_shot"] = self.END_PICK
            if not all(named(s) for s in picks):
                raw["end_shot"] = spec.end_shot
        else:
            self.f["end_shot"] = self.PARAM_NEVER
            if spec.end_shot:
                raw["end_shot"] = spec.end_shot
        self._end_shots = {s for s in picks if named(s)}
        both = spec.clip_both if isinstance(spec.clip_both, dict) else {}
        kind = both.get("clip") if both.get("clip") in MP.SECOND_CLIP_KINDS else "none"
        if spec.clip_both and kind == "none":
            raw["clip_both"] = spec.clip_both
        self.f["clip_both"] = kind
        self.f["clip_both_title"] = str(both.get("title", "") or "")
        secs = both.get("seconds", 4.0)
        self.f["clip_both_seconds"] = ("%g" % float(secs) if isinstance(secs, (int, float))
                                       else str(secs))
        self._clip2_file = both.get("file", "") or ""
        calls = spec.callout_at if isinstance(spec.callout_at, list) else []
        rows = [r for r in calls if isinstance(r, (list, tuple)) and len(r) == 2][
            :self.PARAM_CALLOUT_ROWS]
        self._params_kept_callouts = [r for r in calls if not any(r is s for s in rows)]
        for i in range(self.PARAM_CALLOUT_ROWS):
            row = rows[i] if i < len(rows) else ("", "")
            self.f["callout_secs_%d" % i] = str(row[0])
            self.f["callout_id_%d" % i] = str(row[1])
        self.f["restore_after"] = str(spec.restore_after)
        self._params_raw = raw

    def _collect_advanced(self, spec):
        def number(text, cast=int):
            s = str(text).replace(",", "").strip()
            try:
                return cast(s)
            except ValueError:
                return s

        spec.award_ladder = self.f["award_ladder"]
        spec.shot_award = [[name, number(self._shot_awards.get(name, ""))]
                           for name in self._shot_names
                           if str(self._shot_awards.get(name, "")).strip()] \
            + list(self._params_kept_awards)
        end = self.f["end_shot"]
        if end == self.END_PICK:                         # PAD-314: the ticked shots, in the title's order
            spec.end_shot = [n for n in self._shot_names if n in self._end_shots]
        else:
            spec.end_shot = "" if end == self.PARAM_NEVER else end
        kind = self.f["clip_both"]
        if kind == "same":
            spec.clip_both = {"clip": "same"}
        elif kind == "title":
            spec.clip_both = {"clip": "title", "title": self.f["clip_both_title"],
                              "seconds": number(self.f["clip_both_seconds"], float)}
        elif kind == "file":
            spec.clip_both = {"clip": "file", "file": self._clip2_file}
        else:
            spec.clip_both = {}
        rows = []
        for i in range(self.PARAM_CALLOUT_ROWS):
            secs, cid = self.f["callout_secs_%d" % i], self.f["callout_id_%d" % i]
            if str(secs).strip() or str(cid).strip():
                rows.append([number(secs), number(cid)])
        spec.callout_at = rows + list(self._params_kept_callouts)
        spec.restore_after = number(self.f["restore_after"])
        for key, raw in self._params_raw.items():
            setattr(spec, key, raw)

    def _blank_form(self):
        """No mode open: the greyed form shows no values of the mode that was open before."""
        for key in ("name", "start_shot", "start_count", "seconds", "award", "screen_title", "select_title",
                    "clip_title", "clip_seconds", "light_on_raw", "light_off_raw",
                    "clip_both_title", "balls", "ball_save", "add_ball_max", "start_save_s",
                    "magnet_s", "scoop_s", "coil_s_0", "coil_s_1", "coil_s_2"):
            self.f[key] = ""
        for i in range(self.PARAM_CALLOUT_ROWS):
            self.f["callout_secs_%d" % i] = ""
            self.f["callout_id_%d" % i] = ""
        self._shots_on = set()
        self._end_shots = set()
        self._block_on = set()                                                    # PAD-363
        self._keep_on = set()                                                     # PAD-398
        self._done_on = set()                                                     # PAD-747
        self._shot_awards = {n: "" for n in self._shot_names}
        self._clip2_file = ""
        self._publish_form()
        self.set(labels={}, files={}, preview=None)
        self._preview_path = ""

    def _blank_spec(self):
        """A new mode for the CARD's title. There is no default game: with no title (no
        card, or a card whose build has no port) the refusal says why."""
        if self._profile is None or self._no_port:
            raise MP.ModeProjectError(self._no_port or MP.NO_CARD_HELP)
        return MP.blank_spec(self._profile, taken=MP.start_shots_taken(self.project()))  # PAD-666

    # ------------------------------------------------------------------
    # the title: which card, which port (item 148)
    # ------------------------------------------------------------------
    def _profile_payload(self, p):
        """What the page needs of the shown title: its shots (and how many columns they
        take), the events the start and end lists offer, the measured callouts Pick
        offers, and the early-ending shot list (the Tk tab rebuilt each of these per
        title in _apply_profile and _apply_profile_to_advanced). ``p`` None: no title."""
        if p is None:
            return {"key": "", "label": "", "port": "", "shots": [], "cols": 2,
                    "callouts": [], "callouts_none": "", "events": [],
                    "end_shots": [self.PARAM_NEVER], "ball_shots": [self.BALL_NONE],
                    "mb_on_shots": [self.MB_ON_START], "game_modes": [], "magnet_shot": "",
                    "held_coils": [], "shield_rule": "", "building_floors": [], "building_rule": "", "roster": [], "challenges": [],
                    "places": [], "place_found": False, "done_modes": [], "done_found": False,
                    "follows": [], "follow_found": False,
                    "game_shows": [], "show_numbers": 0, "shakes": [], "shake_max": [], "mode_toys": [],
                    "game_wizards": [], "wizard_shot": "", "wizard_lights": [], "wizard_claims": False}
        names = [n for n, _m in p.shots]
        choices = [{"label": "%s (%d)" % (label, number), "number": number}
                   for label, number in MP.callout_choices(p) if number]
        events = [MP.EVENT_LABELS.get(n, n) for n in (p.events or ())]
        return {"key": p.key, "label": p.label, "port": p.port, "shots": names,
                "cols": 2 if len(names) <= self._TWO_COLUMN_SHOTS else 3,
                "callouts": choices,
                "callouts_none": ("" if choices else
                                  "(no callouts measured on %s: type an id)" % p.label),
                "events": events, "end_shots": [self.PARAM_NEVER, MP.END_SHOT_OTHERS, self.END_PICK],  # PAD-314
                "ball_shots": [self.BALL_NONE] + names,
                "mb_on_shots": [self.MB_ON_START] + names,
                "game_modes": self._game_mode_rows(p),                           # PAD-363
                "game_rules": [n for _i, n in getattr(p, "game_rules", ())],      # PAD-398
                "magnet_shot": getattr(p, "magnet_shot", ""),                    # PAD-381
                "held_coils": [{"name": n, "label": lab, "max_s": MP.coil_max_ms(p, n) / 1000}   # PAD-621: max_s
                               for n, lab in getattr(p, "held_coils", ())[:self.COIL_ROWS]],
                "shield_rule": getattr(p, "shield_rule", ""),                   # PAD-392
                # PAD-589: the floors a mode may send the building to, and the game's own feature it waits on
                "building_floors": [self.BUILDING_NONE] + list(MP.BUILDING_FLOORS.values()),
                "building_rule": getattr(p, "building_rule", ""),
                "roster": list(getattr(p, "roster", ()) or ()),                   # PAD-589: the battle slots
                # ... and whether the game has a battle selection at all (a game without one shows no such start)
                "roster_found": bool(getattr(p, "roster", ())) or "has found" in p.why_not("roster"),
                # PAD-706: ... and whether a pick counts as the battle it replaced (Completed, the city's win)
                "roster_counts": bool(getattr(p, "roster_counts", False)),
                # PAD-2152: the runtime draws the modes' screens (Spike 3): placed by the app, no HUD scene to lay out in
                "drawn_screens": bool(getattr(p, "drawn_screens", False)),
                # PAD-615: the game's challenges a mode may take the place of, and whether it names any at all
                "challenges": list(getattr(p, "challenges", ()) or ()),
                # PAD-619: a build whose start menu takes only challenges of the modes' own (Deadpool, Mando, Star Wars,
                # ...) names none of the game's - and hid the row that picks one of its own
                "challenge_found": (bool(getattr(p, "challenges", ())) or bool(getattr(p, "challenge_menu", 0))
                                    or "has found" in p.why_not("challenge")),
                # ... and, round 2, whether a mode may be a challenge of its own on the game's start menu (how many fit)
                "challenge_new": self.CHALLENGE_NEW if getattr(p, "challenge_menu", 0) else "",
                "challenge_room": int(getattr(p, "challenge_menu", 0) or 0),
                "challenge_by_default": bool(getattr(p, "challenge_by_default", False)),   # PAD-619
                # PAD-710: the game's own modes a mode may run in the place of (and whether it counts as each there),
                # and whether the game names any at all
                "places": [{"id": i, "name": nm, "counts": bool(c)} for i, nm, c in getattr(p, "places", ()) or ()],
                "place_found": bool(getattr(p, "places", ())) or "has found" in p.why_not("place"),
                # PAD-747: the game's own modes whose completion the app sees (a mode may start once some are completed;
                # main: one the app names a start of, else one the game only keeps books of), and whether there are any
                "done_modes": [{"id": i, "name": nm, "main": i < MP.DONE_EXTRA} for i, nm in getattr(p, "done_modes", ()) or ()],
                "done_found": bool(getattr(p, "done_modes", ())) or "has found" in p.why_not("done"),
                # PAD-1537: the game's own modes a mode may run with (its intro and outro), and how the app sees each
                # end: "stop" (every end), "completed" (only that one: else its clock), "clock" (none: its clock)
                "follows": [{"id": i, "name": nm, "ends": e} for i, nm, e in getattr(p, "follows", ()) or ()],
                "follow_found": bool(getattr(p, "follows", ())) or "has found" in p.why_not("with"),
                # PAD-414: what a shake can be - one of the mode's own at a strength, or one of the game's
                # (PAD-474: only the strengths the game itself shakes at; a one-power shaker has hard alone)
                "shakes": ([{"value": w, "label": "a %s shake" % w} for k, w in MP.SHAKE_STRENGTHS.items()
                            if not any(getattr(p, "shake_max_ms", ()) or ()) or MP.shake_max_ms(p, k)]
                           + [{"value": "game:" + n, "label": lab} for n, lab in getattr(p, "shakes", ())]),
                "shake_max": list(getattr(p, "shake_max_ms", ()) or ()),
                # PAD-2074: the toys any mode may move, and the moves each makes
                "mode_toys": [{"name": n, "label": lab, "actions": list(acts)}
                              for n, lab, acts in (getattr(p, "mode_toys", ()) or ())],
                "game_shows": self._game_show_rows(p),                           # PAD-418
                "show_numbers": int(getattr(p, "show_numbers", 0) or 0),          # PAD-1476
                # PAD-436: the game's own mini-wizards a mode can hand over, and the shot that starts a lit one
                "game_wizards": [{"name": n, "film": film} for n, film in getattr(p, "game_wizards", ()) or ()],
                "wizard_shot": getattr(p, "wizard_shot", ""),
                # PAD-473: the ones a mode can light for the start shot (the rest are started), and whether one a mode
                # hands out is left unlit by the game's own lighting (Bond's) or the game's rules still start it too
                "wizard_lights": list(getattr(p, "wizard_lights", ()) or ()),
                "wizard_claims": bool(getattr(p, "wizard_claims", False))}

    def _mode_show_rows(self, p=None):
        """PAD-1476: the light shows the game's OWN modes play (the card's reading, PAD-1475's How it works), as
        picks for a mode's Lights page, its blocks and the co-op intro: ``[{value "#211", label, group, modes}]``,
        a show one mode plays under that mode, one several start under "Started by several of its modes"; []
        until the card is read, when the card is another build than the title shown, or where the build cannot
        play a show by its number. PAD-1475 reopened: a mode's shows are the ones its code starts by a fixed number
        and the ones whose body is its own code (it works the number out as it plays), and the shows the reel saw
        light the playfield that are no mode's come last, under "Other shows seen lighting the playfield"."""
        got = _mode_show_reading(self, p)
        if got is None:
            return []
        p, sh, reading, n_max = got
        lit = getattr(p, "show_lit", None)              # measured: only the ones seen lighting on their own
        fixed = {r[0] for rows in sh.modes.values() for r in rows}
        by_num, order = {}, []
        for cls in list(sh.modes) + sorted({c for c in sh.own.values() if c not in sh.modes}):
            nums = [r[0] for r in sh.modes.get(cls) or ()] + sh.own_shows(cls)
            for num in nums:
                state = MP.show_checked(p, num, fixed)
                if not 0 < num < n_max or state in ("dark", "hangs"):
                    continue
                if num not in by_num:
                    by_num[num] = []
                    order.append(num)
                name = reading.label(cls) if reading is not None else cls
                if name not in by_num[num]:
                    by_num[num].append(name)
        out = []
        for num in order:
            names = by_num[num]
            state = MP.show_checked(p, num, fixed)
            label = sh.names.get(str(num), "") or "Light show %d" % num
            # the mode in the label too: a closed list shows the label alone
            group = names[0] if len(names) == 1 else "Started by several of its modes"
            label += " (%s%s)" % (", ".join(names[:2]), " +%d" % (len(names) - 2) if len(names) > 2 else "")
            out.append({"value": "#%d" % num, "label": label, "group": group, "modes": names, "num": num,
                        "checked": state == "lit"})             # False: not measured on this build yet
        for num in sorted(lit or ()):                       # seen lighting, and no mode's
            if num in by_num or not 0 < num < n_max or MP.show_checked(p, num) == "hangs":
                continue
            label = _show_name(sh, reading, num) or "Light show %d" % num
            out.append({"value": "#%d" % num, "label": "%s (%d)" % (label, num) if label != "Light show %d" % num
                        else label, "group": OTHER_SHOWS, "modes": [], "num": num, "checked": True})
        out.sort(key=lambda r: (r["group"] == OTHER_SHOWS, r["group"] == "Started by several of its modes",
                                r["group"].lower(), r["num"]))
        return out

    def _show_pick(self, p=None):
        """PAD-1475 reopened: what "Another, by its number" needs: ``{max, names {n: name}, seen {n: "lit"|"dark"}}``
        - the highest number the game's table has, every number's name where one is known (the port's, else its
        mode's) and what the show reel saw of it; {} where no show can be played by its number."""
        got = _mode_show_reading(self, p)
        p = p if p is not None else self._title()
        n_max = int(getattr(p, "show_numbers", 0) or 0) if p is not None else 0
        if not n_max:
            return {}
        names, seen = {}, {}
        if got is not None:
            _p, sh, reading, _n = got
            fixed = {r[0] for rows in sh.modes.values() for r in rows}
            for num in range(1, n_max):
                name = _show_name(sh, reading, num)
                if name:
                    names[str(num)] = name
                state = MP.show_checked(p, num, fixed)
                if state:
                    seen[str(num)] = state
        return {"max": n_max - 1, "names": names, "seen": seen}

    def _publish_mode_shows(self):
        """PAD-1476: the page's ``mode_shows`` (the picks above), and the card read for them when it is not yet."""
        if self._how is None:
            self._how_kick()
        self.set(mode_shows=self._mode_show_rows(), show_pick=self._show_pick())

    @staticmethod
    def _game_show_rows(p):
        """PAD-418: the title's own light shows a mode can play, ``[{name, kind, secs}]`` in the port's order."""
        return [{"name": n, "kind": k, "secs": secs} for n, k, secs in getattr(p, "game_shows", ()) or ()]

    @staticmethod
    def _game_mode_rows(p):
        """PAD-363: the title's modes a mode can hold off, for the ticks: a name the title gives two of its
        modes (Deadpool's two Quests) carries its number."""
        rows = list(getattr(p, "game_modes", ()))
        seen = {}
        for _i, name, _on in rows:
            seen[name] = seen.get(name, 0) + 1
        return [{"id": i, "label": name if seen[name] == 1 else "%s (%d)" % (name, i)} for i, name, _on in rows]

    #: the note on a port the app worked out itself and no Try it has run yet: Write leaves
    #: the modes off a card until one has (mode_write.card_refusal)
    DERIVED_UNPROVEN = ("Check this game (or press Try it) once first: the app worked out by "
                        "itself how to run modes on %s, and until the game has run with them on "
                        "this PC, Write leaves them off the card.")
    #: ... and once a Try it ran the game with it live
    DERIVED_RAN = ("The app worked out by itself how to run modes on %s, and the game has run "
                   "with them on this PC (Check this game or Try it), so Write puts them on the "
                   "card. Try each mode before you trust it on a machine.")
    #: the status and the grey form's words while the card is being read
    READING_WORDS = "Reading which game build the card is, and what it offers (see above)."

    def _title_card(self, project):
        """``(card, via)``: the card whose game the modes are for. The project's own card
        (mode_project.project_card); a project that names none takes the "Try it on" card
        (the Emulate tab's), so a bare folder can still be pointed at a game. Never opens
        an image."""
        card = MP.project_card(project) if project else None
        if card is not None or not project:
            return card, "project"
        var = self._export("emulate_card_var")
        path = ((var.get() if var is not None else "") or "").strip().strip('"')
        if not path:
            return None, ""
        try:
            _made, run = MP.project_cards(project, path)
        except Exception:                                   # noqa: BLE001
            run = None
        if run is None or not run.game_dir:
            return None, ""
        return MP.ProjectCard(run.image, run.game_dir, run.version,
                              "the \"Try it on\" card's %s" % (run.source or "file name")), "try_on"

    def _profile_of_read(self, tr, label):
        """``(profile, why, note)`` from a finished read: the profile of the port it found
        (shipped or worked out on this machine), else None and why in words."""
        if not tr.port_path:
            return None, MP.no_port_words(label, tr.port_missing), ""
        try:
            prof = MP.remember_profile(MP.profile_from_port(tr.port_path))
        except MP.ModeProjectError as e:
            self._say("the app's port for %s cannot be used: %s" % (label, e))
            return None, ("Modes of your own can't be made for %s yet: what the app worked out "
                          "for it cannot be used (the log says why)." % label), ""
        if tr.port_origin == "derived" and not tr.port_proven:
            return prof, "", self._with_switch_note(self._derived_words(prof), prof)
        return prof, "", self._port_note(prof)

    def _heal_card_record(self, project, card, tr, profile, label):
        """PAD-1100: ``(card, label)`` once the project's record says the build its card IS.

        A read (``tr``) names the card's game program: a SHIPPED port matched on that very
        program is that build (a port matches its own build and edition only), else the card's
        own primary index says it. A record naming another build (Brombomb's dual-boot GZ 1.16
        card recorded as 1.13) is corrected (:func:`.mode_project.heal_card_record`) so Load
        modes, Copy to, Write and Try it ask for the build the tab shows."""
        game, version = tr.game, tr.version
        if (profile is not None and tr.port_origin == "shipped"
                and profile.game_dir == tr.game and profile.version):
            parts = str(profile.version).split(".")
            game, version = profile.game_dir, ".".join(parts + ["0"] * (3 - len(parts)))
        if not MP.heal_card_record(project, card, game, version):
            return card, label
        healed = MP.project_card(project)
        if healed is None or not healed.game_dir:
            return card, label
        new = MP.title_label(healed.game_dir, healed.version)
        self._say("the project recorded its card %s as %s; the card's game program is %s, so "
                  "the record now says so" % (MP.file_name(card.image), label, new))
        self._title_key = self._card_key(healed, "project")
        self._title_files = self._title_files_sig(project)
        return healed, new

    def _derived_words(self, profile):
        from ...plugins.stern import mode_write as MW
        return (self.DERIVED_UNPROVEN if MW.derived_not_run(profile)
                else self.DERIVED_RAN) % profile.label

    def _port_note(self, profile):
        """The unproven note for a port found before (or without) a read: a port outside the
        shipped folder was worked out on this machine, and nothing has run it yet, whatever
        its header says."""
        if os.path.isabs(profile.port or ""):
            note = self._derived_words(profile)
        else:
            checked = self._check_record(profile)
            note = ("" if profile.proven or (checked is not None and checked.ok)
                    else "Unproven: " + profile.proven_note)
        return self._with_switch_note(note, profile)

    @staticmethod
    def _with_switch_note(note, profile):
        """*note* with the port's own word on its switch-line shots, when it has one."""
        extra = str(getattr(profile, "switch_shots_note", "") or "").strip()
        if not extra:
            return note
        return (note + " " + extra).strip() if note else "Unproven: " + extra

    def _apply_project_title(self, project):
        """Which game the modes are for, from the CARD, and what that build offers. There is
        no default game: a project with no card, a card that cannot be read and a build with
        no port all leave the form greyed with the reason in words."""
        card, via = self._title_card(project)
        self._title_key = self._card_key(card, via)          # PAD-434: _title_stale
        self._title_files = self._title_files_sig(project)
        profile, text, note, no_port = None, "", "", ""
        self._title_read = None
        origin = ""
        if card is None:
            if project:
                no_port = note = MP.NO_CARD_HELP     # said once, in the note (the head: counts)
            self._clear_reading()
        elif not card.game_dir:
            probed = MP.probed_card_title(card.image) if card.image else None
            if (probed is None and card.image and os.path.isfile(card.image)
                    and card.image not in self._probe_gave_up):
                self._probe_card(card.image)
                text = "Card: %s. Reading which game it is from the card..." % MP.file_name(card.image)
                no_port = "Reading which game the card is."
            elif card.image and not os.path.isfile(card.image):
                # PAD-623: said apart from a card that would not read, so the fix is plain
                text = ("Card: %s is not on this computer any more (moved or deleted?), so which "
                        "game it is cannot be read and modes cannot be made for it. Select card "
                        "to point the project at it." % MP.file_name(card.image))
                no_port = note = text
            else:
                text = ("Card: %s. Which game it is could not be read, so modes cannot be made "
                        "for it." % MP.file_name(card.image))
                no_port = note = text
        else:
            name = MP.file_name(card.image)
            label = MP.title_label(card.game_dir, card.version)
            kind, got = self.title_read(card)
            why = ""
            if kind == "done":
                self._title_read = got
                profile, why, note = self._profile_of_read(got, label)
                origin = got.port_origin
                if via == "project":
                    card, label = self._heal_card_record(project, card, got, profile, label)
            else:
                # a port already on this machine (shipped, or worked out earlier) is used at
                # once; a read that runs meanwhile only adds what it finds
                profile = MP.profile_for_card(card.game_dir, card.version, arch=MP.card_arch(card.image))
                if profile is not None:
                    note = self._port_note(profile)
                    origin = "shipped" if not os.path.isabs(profile.port) else "derived"
                elif kind == "reading":
                    why = self.READING_WORDS
                elif kind == "failed":
                    why = "The card could not be read, so modes cannot be made for it: %s" % got
                elif kind == "cancelled":
                    why = ("Reading %s was stopped, so which build it is and what it offers is "
                           "not known yet. Press Read again to finish it." % label)
                else:
                    why = MP.no_port_words(label)
            if profile is None:
                text = "Card: %s, %s (from %s)." % (name, label, card.source)
                no_port = why
                note = "" if kind in ("reading", "cancelled", "failed") else why
            else:
                text = ("Card: %s, %s (from %s). Modes of your own use its %d shots."
                        % (name, profile.label, card.source, len(profile.shots)))
            if kind == "none" or (self.get("reading") or {}).get("card") not in ("", None, name):
                self._clear_reading()          # nothing read here, or another card's words
        insider_note = ""
        if profile is not None and not profile.insider_gate:
            no_port = note = MP.insider_gate_words(profile.label)   # item 166: no gate, no modes
        elif profile is not None:
            insider_note = MP.INSIDER_TAB_NOTE              # PAD-1204: says what keeps Insider Connected
        self._no_port = no_port
        self._profile = profile
        self._card_bound = bool(card is not None and card.game_dir and profile is not None)
        self._shown = None
        self._stock_build = self._stock_build_for(project)
        details = ""
        if (no_port and no_port == note and card is not None and card.game_dir
                and kind not in ("reading", "cancelled", "failed")):
            # a card with no port: what still works, and the SDK pointer in a tooltip
            details = MP.NO_PORT_DETAILS
            if self._game_changeable_ids():
                note = "%s %s" % (note, MP.NO_PORT_STILL)
        self._title_note = note
        from ...plugins.stern import mode_write as MW
        checked = self._check_record(profile)
        self.set(check_offer=bool(profile is not None and not no_port),
                 check_wanted=bool(profile is not None and not no_port and (
                     MW.derived_not_run(profile) or not (profile.proven or (
                         checked is not None and checked.ok)))),
                 check_done=(None if checked is None else {
                     "ok": checked.ok, "when": checked.when,
                     "text": checked.summary(profile.label)}))
        self.set(title_text=text, title_note=note, no_port=no_port, title_origin=origin,
                 no_port_details=details,
                 # a title with no spare sounds can still take a mode's end sound
                 own_any_ok=bool(profile is not None and not (
                     profile.why_not("own_sound") and self._own_extra_why(profile))),
                 card_label=(MP.title_label(card.game_dir, card.version)
                             if card is not None and card.game_dir else ""),
                 write_waits=bool(profile is not None and MW.derived_not_run(profile)),
                 title_via=via, no_card=no_port == MP.NO_CARD_HELP,
                 title_label=profile.label if profile is not None else "",
                 title_port=MP.file_name(profile.port) if profile is not None else "",
                 title_shots=len(profile.shots) if profile is not None else 0,
                 insider_note=insider_note)
        if profile is not None and profile.key != self._applied_key:
            self._apply_profile(profile)
        elif profile is None:
            self._clear_shots()         # an open mode shows its own title again (_open)
        self._grey_what_the_title_cannot(self._spec is not None)

    def _probe_card(self, image):
        """Read a renamed card's title from its own index, OFF the UI loop (it opens the
        image), then refresh. The answer is cached in mode_project."""
        if image in self._probing:
            return
        self._probing.add(image)
        threading.Thread(target=MP.probe_card_title, args=(image,), daemon=True,
                         name="modes-card-probe").start()
        self.ctx.loop.after(250, self._poll_probe, image, 0)

    def _poll_probe(self, image, tries=0):
        if (MP.probed_card_title(image) is None and os.path.isfile(image)
                and tries < self._PROBE_TRIES):
            self.ctx.loop.after(250, self._poll_probe, image, tries + 1)
            return
        self._probing.discard(image)
        if MP.probed_card_title(image) is None:
            self._probe_gave_up.add(image)
        self.refresh()

    def _apply_profile(self, p, said=None):
        """Show title ``p``: its shots, and the ready-made modes of the card's title under
        Examples."""
        names = [n for n, _m in p.shots]
        self._shot_names = names
        self._shots_on = {n for n in self._shots_on if n in names}
        self._end_shots = {n for n in self._end_shots if n in names}             # PAD-314
        self._block_on = {i for i in self._block_on if i in {j for j, _n, _on in p.game_modes}}   # PAD-363
        self._keep_on = {r for r in self._keep_on if r in {n for _i, n in getattr(p, "game_rules", ())}}   # PAD-398
        self._done_on = {i for i in self._done_on if i in {j for j, _n in getattr(p, "done_modes", ()) or ()}}   # PAD-747
        self._shot_awards = {n: self._shot_awards.get(n, "") for n in names}
        self._applied_key = p.key
        self._say(said or "modes here are for %s: %d shots, from %s" % (p.label, len(names), p.port))
        self.set(profile=self._profile_payload(p), shots_text="")
        self._publish_mode_shows()                                                  # PAD-1476
        self._publish_form()
        self._publish_examples()

    def _clear_shots(self):
        """No title to show (no card, a card being read, or a build with no port): no shot
        names at all, no events, no callouts."""
        self._shot_names = []
        self._shots_on = set()
        self._end_shots = set()
        self._shot_awards = {}
        self.f["start_shot"] = ""
        self._applied_key = None
        if self._no_port in (self.READING_WORDS, "Reading which game the card is."):
            words = "(no shots yet: reading which game the card is)"
        elif self._no_port == MP.NO_CARD_HELP:
            words = "(no shots: this project names no card)"
        else:
            words = "(no shots: modes of your own can't be made for this card yet)"
        self.set(profile=self._profile_payload(None), shots_text=words, mode_shows=[], show_pick={})
        self._publish_form()
        self._publish_examples()

    #: PAD-381: rows for the other mechanisms (a Godzilla Premium has two)
    COIL_ROWS = 3

    def _set_editor_state(self, on):
        self._editor_open = bool(on)
        self.set(open=bool(on))
        self._grey_what_the_title_cannot(on)

    _editor_open = False

    def _grey_what_the_title_cannot(self, on=True):
        """Each part the title cannot do is greyed, with the reason in words; a card with no
        port shows the open mode read-only (Delete stays). No title at all greys every part."""
        p = self._shown or self._profile
        on = bool(on) and self._spec is not None
        if p is None:
            dis = {k: True for k in ("screen", "clip", "lights", "countdown", "own_sound",
                                     "end_game", "clip_both", "stack", "events", "film_clip",
                                     "film_still", "film_sound", "own_extra", "lit_shots",
                                     "show_order", "multiball", "ball_save", "give_way", "block", "own_game",
                                     "magnet", "scoop", "coils", "shield", "building", "shaker", "shows",
                                     "wizard", "roster", "challenge", "place", "done", "with")}
            self.set(reasons={}, limits={}, dis=dis, hide={}, editor_on=False, dup_ok=False,
                     del_ok=bool(on or self._code_slug))
            return
        # PAD-479: a reason in `limits` is the game's own limit (nothing left for the app to find): the page
        # says it in grey, not yellow
        reasons, dis, limits = {}, {}, {}
        is_limit = getattr(p, "limit", lambda part: False)
        # PAD-420: a part the machine has no hardware for is left out of the page, not explained
        absent = set(getattr(p, "absent", ()) or ())
        hide = {part: True for part in absent}
        for part in self._PART_SECTIONS:
            why = p.why_not(part)
            dis[part] = bool(why) or part in absent
            if why and part not in absent:
                reasons[part] = "Not on this game: " + why
                limits[part] = is_limit(part)          # PAD-475: Magnet where the game uses it itself
        sound, sound_limit = [], []
        dis["countdown"] = bool(p.why_not("countdown"))
        if dis["countdown"]:
            (sound_limit if is_limit("countdown") else sound).append(p.why_not("countdown"))
        dis["own_sound"] = bool(p.why_not("own_sound"))
        dis["end_game"] = not p.callout_time_up
        own_end = "" if dis["own_sound"] else " A sound of the mode's own (My sound…) can play then instead."
        if not p.callout_time_up and is_limit("end_game"):
            sound_limit.append("%s's voice has no time-is-up line (every callout on the card was checked), so "
                               "the game's own call cannot play when time is up.%s" % (p.label, own_end))
        elif not p.callout_time_up and not dis["own_sound"]:
            sound.append("The app does not know %s's time-up callout, so the game's own call cannot play when "
                         "time is up.%s" % (p.label, own_end))
        elif not p.callout_time_up:
            sound.append("The app does not know %s's time-up callout, so nothing plays when time "
                         "is up and a sound of the mode's own has no call to replace." % p.label)
        elif p.why_not("own_sound"):
            sound.append(p.why_not("own_sound"))
        if sound:
            reasons["sound"] = "Not on this game: " + " ".join(sound)
        if sound_limit:
            reasons["sound_limit"] = "Not on this game: " + " ".join(sound_limit)
            limits["sound_limit"] = True
        why = self._own_extra_why(p)
        dis["own_extra"] = bool(why)
        if why:
            reasons["own_extra"] = "Not on this game yet: " + why
        why = "" if why else self._own_music_why(p)
        dis["own_music"] = bool(why)
        if why and is_limit("own_music"):
            reasons["own_music"] = "Not on this game: " + why
            limits["own_music"] = True
        elif why:
            reasons["own_music"] = "Not on this game yet: " + why
        dis["lit_shots"] = getattr(p, "lamps", -1) == 0
        if dis["lit_shots"]:
            reasons["lit_shots"] = ("Not on this game yet: the app does not know which light is in "
                                    "front of each of %s's shots, so none can be lit." % p.label)
        # a mode's screen and clip are what "stays up" and "priority" act on: with neither,
        # the whole Show page is one sentence and those two grey with it
        dis["show_order"] = bool(dis["screen"] and dis["clip"])
        if dis["show_order"]:
            reasons["show_all"] = (
                "Not on this game yet: a mode cannot show a screen or a clip of its own on %s. "
                "It still scores, counts down and ends as set on the other pages." % p.label)
            reasons["show_order"] = ("Not on this game yet: these act on a mode's own screen and "
                                     "clip, and %s cannot show either." % p.label)
        note = getattr(p, "sound_note", "")
        if note and (p.can("countdown") or p.can("own_sound")):
            reasons["sound_unheard"] = "Not heard yet: " + note
        why = "" if p.can("clip") else ("a second clip, since a mode cannot add a clip on %s "
                                        "(Clip says why)." % p.label)
        dis["clip_both"] = bool(why)
        if why:
            reasons["clip_both"] = "Not on this game: " + why
        why = p.why_not("stack")
        dis["stack"] = bool(why)
        if why:
            reasons["stack"] = "Not on this game: " + why
        elif getattr(p, "stack_note", ""):
            reasons["stack"] = p.stack_note         # item 164: live, but multiballs only
            limits["stack"] = is_limit("stack")     # PAD-479: Beatles' songs always run
        # PAD-363: giving way needs what stack no needs (knowing a game's mode runs); holding them off needs
        # the port's block lines (game_mode_blocks.py)
        dis["give_way"] = dis["stack"]
        dis["block"] = not getattr(p, "game_modes", ())
        if dis["block"]:
            reasons["block"] = ("Not on this game yet: the app has not found where %s starts its own modes, so "
                                "a mode cannot keep them from starting; set to hold them off, it gives way to "
                                "them instead." % p.label)
        dis["own_game"] = not getattr(p, "own_game", False)                 # PAD-1400
        if dis["own_game"]:
            reasons["own_game"] = ("Not on this game yet: the app has not found where %s adds its own points, "
                                   "makes its calls and starts its modes, so a mode cannot switch them off."
                                   % p.label)
        off = []
        for take, part, words in self._FILM_PARTS:
            dis["film_" + take] = not p.can(part)
            if not p.can(part):
                off.append(words)
        if off:
            what = off[0] if len(off) == 1 else ", ".join(off[:-1]) + " or " + off[-1]
            reasons["film"] = ("Not on this game: cutting %s from a film, because %s cannot use "
                               "%s (the sections above say why)."
                               % (what, p.label, "it" if len(off) == 1 else "them"))
        why = p.why_not("events")
        dis["events"] = bool(why)
        if why:
            reasons["events"] = "Not on this game: " + why
        editor_on = on and not self._no_port
        self.set(reasons=reasons, limits={k: True for k, v in limits.items() if v}, dis=dis, hide=hide, editor_on=editor_on,
                 dup_ok=bool(editor_on or (self._code_slug and not self._no_port)),
                 del_ok=bool(on or self._code_slug))

    @staticmethod
    def _own_extra_why(p):
        """Why the mode's start sound, shot sound and music cannot be carried on title ``p``
        ("" when they can): each rides on a stock sound the game never plays (a carrier,
        mode_sounds), and only titles whose carriers were measured have any. Without them a
        Write and a Try it would drop the three with only a log line."""
        from ...plugins.stern import mode_sounds as MS
        if p is None:
            return ""
        if MS.profile_carriers(p.key) is not None:
            return ""
        if (p.game_dir, p.version) in MS.FIXED_LENGTH:
            return ("%s cannot play a mode's own start sound, shot sound or music. A newer version of the game can."
                    % p.label)
        return ("the app has not found spare sounds on %s to carry a mode's own start sound, "
                "shot sound and music, so they cannot be picked here." % p.label)

    @staticmethod
    def _own_music_why(p):
        """Why a mode's own MUSIC cannot be carried on title ``p`` when its calls can ("" when it
        can): item 163, a title whose music plays another way has no stock tune to carry it."""
        from ...plugins.stern import mode_sounds as MS
        if p is None:
            return ""
        c = MS.profile_carriers(p.key)
        if c is None or c.music:
            return ""
        if MP.own_music_none(p.game_dir, p.version, p.arch):            # PAD-479: a game limit
            return ("every piece of music on %s is one the game itself plays, so none is spare to carry a "
                    "mode's own music, and the game's music plays on under the mode." % p.label)
        return ("the app has not found a stock tune on %s to carry a mode's own music, so it "
                "cannot be picked here." % p.label)

    def _retarget_for_title(self, spec):
        p = self._profile
        self._retarget_note, self._retarget_saved = "", None
        if spec is None:
            return spec
        if not self._card_bound:
            return self._show_on_its_own_title(spec)
        new, dropped = MP.retarget(spec, p)
        self._retarget_refuses = bool(dropped)
        self._retarget_note = self._retarget_words(spec, new, dropped, p)
        if spec.title != p.key or dropped:
            self._say("%s now runs on %s%s" % (
                spec.name, p.label,
                "; " + self._retarget_note if self._retarget_note else ""))
        return new

    @staticmethod
    def _retarget_words(old, new, dropped, p):
        """What opening ``old`` on this card changed, in words: :func:`.mode_project.retarget_words`
        (the same words Copy to... reports)."""
        return MP.retarget_words(old, new, dropped, p)

    @staticmethod
    def _retarget_advanced_words(old, new, dropped, p):
        return MP.retarget_advanced_words(old, new, dropped, p)

    def _note_retarget_in_status(self):
        note = self._retarget_note
        if not note or self._spec is None or self._no_port:
            return
        text = self.get("status") or ""
        saved = self._retarget_saved == self._slug
        ready = "Ready to build."
        refuses = self._retarget_refuses
        if not saved and refuses and text.startswith(ready):
            text = "Ready to build once saved: any edit here saves it." + text[len(ready):]
        tail = ("Its file now has this card's shots." if saved
                else "Until then its file is unchanged, and a build refuses it." if refuses
                else "Its file is unchanged until an edit; a build uses this card's numbers.")
        self.set(status="%s %s%s. %s" % (text, note[0].upper(), note[1:], tail))

    def _show_on_its_own_title(self, spec):
        """No card says which game: the mode is shown on the title its own file names. A
        title this app has no port for leaves it read-only, with the reason."""
        try:
            own = MP.profile(spec.title)
        except MP.ModeProjectError:
            own = None
        if own is None:
            self._shown = None
            if not self._no_port:
                self._no_port = ("%s was made for %s, a game the app can't run modes on here, so "
                                 "it is shown read-only." % (spec.name, spec.title or "another game"))
            return spec
        self._shown = own
        if own.key != self._applied_key:
            self._apply_profile(own, said="%s is shown with the shots of %s, the game it was made for"
                                % (spec.name, own.label))
        return spec

    def _note_no_port_in_status(self):
        no_port = self._no_port
        if no_port:
            if no_port == MP.NO_CARD_HELP:
                head = "Modes cannot be built yet: this project names no card (see above)."
            elif no_port == self.READING_WORDS:
                head = "Modes cannot be built for this card yet: " + no_port[:1].lower() + \
                    no_port[1:]
            elif self._title_note.startswith(no_port):
                head = "Modes of your own can't be built for this card yet (see above)."
            else:
                head = "Modes cannot be built for this card yet: " + no_port
            self.set(status=head + (" The mode is shown as it was saved, read-only."
                                    if self._spec is not None else ""))

    # ------------------------------------------------------------------
    # files into the mode folder
    # ------------------------------------------------------------------
    def _copy_in(self, src, dest_name):
        folder = MP.mode_folder(self._open_project, self._slug)
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, dest_name)
        if os.path.abspath(src) != os.path.abspath(dest):
            _bring_in(src, dest)  # Simon (2026-12-04): no hidden personal data
        return dest_name

    def _choose(self, title, types, dest_stem, attr, mode_var, fallback):
        if self._spec is None or not self.get("editor_on"):
            return None
        if mode_var is not None and self.f.get(mode_var) != "file":
            self._edit(mode_var, "file")            # the radio the person clicked
        path = self.window.ask_open("modes_file", title, types)
        if not path:
            if not getattr(self._spec, attr) and mode_var is not None:
                self._edit(mode_var, fallback)
            return None
        name = self._copy_in(path, dest_stem + os.path.splitext(path)[1].lower())
        setattr(self._spec, attr, name)
        self._say("%s: copied %s into the mode's folder" % (self._spec.name, os.path.basename(path)))
        self.save_now()
        return name

    @rpc
    def lay_out_screen(self, slug=None):
        """PAD-323: "Lay out on the screen…" - the Scenes editor on the title's HUD scene with
        this mode's screen in it, to move, size and put under the HUD's own pictures; the
        layout is saved into the mode (``screen_layout``). PAD-2507: a game whose modes' screens
        the runtime draws (Spike 3) has no such scene; its own editor opens on this page."""
        project = self.project()
        slug = slug or self._code_slug or self._slug
        if not project or not slug:
            return False
        self._save_if_edited()
        if getattr(self._profile, "drawn_screens", False):
            ok, why = self._s3_open(slug)
            if not ok:
                compat.messagebox.showinfo("Lay out on the screen", "The screen cannot be laid out: %s." % why)
            return ok
        text = self.window.service("text")
        scenes = getattr(text, "scenes", None)
        if scenes is None:
            self._say("Lay out on the screen: the Scenes tab is not available.")
            return False
        ok, why = scenes.open_mode_layout(project, slug)
        if not ok:
            compat.messagebox.showinfo("Lay out on the screen", "The screen cannot be laid out "
                                       "in the Scenes editor: %s." % why)
        return ok

    def _laid_out(self, spec):
        """The person placed the mode's screen (on a drawn screen its boxes count, else its numbers)."""
        if getattr(self._profile, "drawn_screens", False):
            return S3L.is_set(spec)
        return bool(MA.clean_layout(spec.screen_layout))

    def layout_changed(self, slug):
        """The Scenes editor saved mode *slug*'s ``screen_layout`` into its file: the mode
        held here takes it too, so the next save of the form keeps it."""
        project = self.project()
        if not project:
            return
        if self._spec is not None and self._slug == slug:
            try:
                got = MP.load(os.path.join(MP.mode_folder(project, slug), MP.MODE_FILE))
            except (OSError, ValueError):
                return
            self._spec.screen_layout = dict(got.screen_layout or {})
            if slug in self._found:
                self._found[slug].screen_layout = dict(got.screen_layout or {})
            self.set(screen_laid_out=self._laid_out(got))
        elif self._code_slug == slug:
            self._show_code(slug)

    @rpc
    def choose(self, what):
        """"My picture…", "My video…", "My sound…" and the second clip's video."""
        if what == "art":
            return self._choose("Choose the screen's picture", [("PNG pictures", "*.png")], "art",
                                "screen_art", "art_mode", "panel")
        if what == "clip":
            return self._choose("Choose a video", self.VIDEO_TYPES, "clip", "clip_file", "clip",
                                "none")
        if what == "end":
            return self._choose("Choose the sound", [("WAV sounds", "*.wav")], "end", "end_sound",
                                "end_mode", "game")
        for attr, mode_var, words, stem in self._OWN_SOUNDS:
            if what == attr:
                why = self._own_extra_why(self._shown or self._profile)
                if not why and attr == "music":
                    why = self._own_music_why(self._shown or self._profile)
                if why:
                    # the page greys these three; a call made anyway picks nothing
                    self._say("%s: %s" % (words, why))
                    return None
                return self._choose("Choose the sound: %s" % words.lower(),
                                    [("WAV sounds", "*.wav")], stem, attr, mode_var, "none")
        if what == "clip2":
            return self._choose_second_clip()
        return None

    def _choose_second_clip(self):
        if self._spec is None or not self.get("editor_on"):
            return None
        if self.f["clip_both"] != "file":
            self._edit("clip_both", "file")
        path = self.window.ask_open("modes_file", "Choose the second clip's video",
                                    self.VIDEO_TYPES)
        if not path:
            if not self._clip2_file:
                self._edit("clip_both", "none")
            return None
        self._clip2_file = self._copy_in(path, "clip2" + os.path.splitext(path)[1].lower())
        self._say("%s: copied %s into the mode's folder" % (self._spec.name, os.path.basename(path)))
        self.save_now()
        return self._clip2_file

    # ------------------------------------------------------------------
    # New / Examples / Duplicate / Delete
    # ------------------------------------------------------------------
    def _refusal(self):
        """Why no mode can be added here now ("" when one can): no title (no card, a card
        being read, a build with no port). The page greys the buttons; this is the server's
        own check, so a call made anyway writes nothing."""
        if self._no_port:
            return self._no_port
        if self._profile is None:
            return MP.NO_CARD_HELP
        return ""

    def new_mode(self, name="NEW MODE", spec=None):
        project = self.project()
        if not project:
            return None
        why = self._refusal()
        if why:
            raise MP.ModeProjectError(why)
        self._save_if_edited()
        slug, _spec = MP.new_mode(project, name, spec if spec is not None else self._blank_spec())
        self._say("%s (modes/%s)" % ("added the example" if spec else "made a new mode", slug))
        self._code_slug = None
        self.refresh(select=slug)
        return slug

    @rpc
    def new(self):
        try:
            return self.new_mode()
        except MP.ModeProjectError as e:
            compat.messagebox.showinfo("New mode", str(e))
            return None

    @rpc
    def example(self, name):
        """A form example from the Examples menu (the card's title's own list)."""
        why = self._refusal()
        if why:
            compat.messagebox.showinfo("Example mode", why)
            return None
        spec = dict(MP.examples_for(self._profile)).get(name)
        if spec is None:
            compat.messagebox.showinfo("Example mode", "%s is not an example for %s."
                                       % (name, self._profile.label))
            return None
        try:
            return self.new_mode(name, spec)
        except MP.ModeProjectError as e:
            compat.messagebox.showinfo("Example mode", str(e))
            return None

    @rpc
    def duplicate(self):
        if self._code_slug:
            return self._duplicate_code(self._code_slug)
        if self._slug is None:
            return None
        why = self._refusal()
        if why:
            compat.messagebox.showinfo("Duplicate mode", why)
            return None
        self._save_if_edited()
        try:
            slug, _spec = MP.duplicate_mode(self.project(), self._slug)
        except MP.ModeProjectError as e:
            compat.messagebox.showinfo("Duplicate mode", str(e))
            return None
        self._say("duplicated %s as modes/%s" % (self._slug, slug))
        self.refresh(select=slug)
        return slug

    @rpc
    def copy_to(self, dest=None):
        """Copy to..., under the list: this project's modes go into another card's project
        (``dest``, else its folder is asked for), each matched to that card's title as opening
        it there would match it (:func:`.mode_project.copy_modes`). A message box sums it up
        and the log gets a line per mode; the copies are looked at in THAT project's Modes
        tab, so nothing here changes. Returns the report, or None."""
        project = self.project()
        if not project:
            return None
        self._save_if_edited()
        if not dest:
            dest = self.window.ask_folder(
                "modes_copy_to", "Copy the modes to another card's project: pick its folder",
                initialdir=os.path.dirname(os.path.normpath(project)))
        if not dest:
            return None
        try:
            report = MP.copy_modes(project, os.path.normpath(str(dest)))
        except MP.ModeProjectError as e:
            compat.messagebox.showinfo("Copy modes", str(e))
            return None
        for line in report.lines():
            self._say("copied to %s: %s" % (report.dest, line))
        compat.messagebox.showinfo("Copy modes", report.summary())
        return report.to_json()

    @rpc
    def port_to(self, dest=None):
        """Port to... (PAD-396): every mode here into a project of this game's other model (the Pro
        beside the Premium/LE; ``dest``, else its folder is asked for), as Copy to... copies them, but
        each mode ported there before is replaced, keeping the shots and mechanisms set for that model
        there (:func:`.mode_project.port_modes`). Returns the report, or None."""
        project = self.project()
        if not project:
            return None
        self._save_if_edited()
        if not dest:
            dest = self.window.ask_folder(
                "modes_copy_to", "Port the modes to the other model's project: pick its folder",
                initialdir=os.path.dirname(os.path.normpath(project)))
        if not dest:
            return None
        dest = os.path.normpath(str(dest))
        try:
            over = MP.port_replaces(project, dest)
        except (MP.ModeProjectError, OSError):
            over = []
        if over and not compat.messagebox.askyesno(
                "Port modes", "%s %s already in %s from an earlier port. Put this project's over %s? "
                "The shots and mechanisms you set there for that model are kept." % (
                    ", ".join(over), "is" if len(over) == 1 else "are",
                    os.path.basename(dest), "it" if len(over) == 1 else "them")):
            return None
        try:
            report = MP.port_modes(project, dest)
        except MP.ModeProjectError as e:
            compat.messagebox.showinfo("Port modes", str(e))
            return None
        for line in report.lines():
            self._say("ported to %s: %s" % (report.dest, line))
        compat.messagebox.showinfo("Port modes", report.summary().replace("Copied ", "Ported ", 1))
        return report.to_json()

    @rpc
    def save_file(self, which="this"):
        """Save to a file... (PAD-281): the open mode (``which`` "this") or every mode here
        ("all") into a zip to keep or to share; Load from a file... brings it into any
        project. Returns the zip's path, or None."""
        project = self.project()
        if not project:
            return None
        self._save_if_edited()
        slug = self._code_slug or self._slug
        if which == "this" and (not slug or self._game_mode is not None):
            return None
        slugs = [slug] if which == "this" else None
        name = (self._spec.name if which == "this" and self._spec and not self._code_slug
                else slug if which == "this" else os.path.basename(os.path.normpath(project))
                + " modes")
        stem = re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "modes"
        path = self.window.ask_save(
            "modes_file", "Save %s to a file" % ("this mode" if which == "this" else
                                                  "every mode"),
            initialfile=stem + ".zip", filetypes=[("PAD modes", "*.zip")],
            defaultextension=".zip")
        if not path:
            return None
        try:
            done = MP.export_modes(project, path, slugs)
        except (MP.ModeProjectError, OSError) as e:
            compat.messagebox.showinfo("Save modes", str(e))
            return None
        self._say("saved %s to %s" % (", ".join("modes/" + s for s in done), path))
        return path

    @rpc
    def maker_crashes(self):
        """PAD-1794: the crashes of the modes this maker shared, from the machines whose owners share them (no sign
        of which machine), in a text file opened to read."""
        from ...core import machine_cloud as MC
        if not MC.url():
            compat.messagebox.showinfo("Crashes of your modes", "This copy of the app has no report server set.")
            return False
        if not MC.maker_key() and not compat.messagebox.askyesno(
                "Crashes of your modes",
                "Modes you save to a file from now on carry an id of yours. When a machine owner lets their machine "
                "send its crash reports and shares them with makers, a crash in one of your modes reaches you here. "
                "You never see which machine it came from.\n\nModes you shared before keep working. They just "
                "don't carry the id until you save them again.\n\nTurn it on?"):
            return False
        MC.maker_key(create=True)

        def run():
            from ..shellx_common import open_in_text_viewer
            try:
                rows = MC.maker_reports()
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                why = str(e)
                self.ctx.loop.post(lambda: compat.messagebox.showinfo(
                    "Crashes of your modes", "Couldn't read them: %s" % why))
                return
            if not rows:
                self.ctx.loop.post(lambda: compat.messagebox.showinfo(
                    "Crashes of your modes", "No machine has sent a crash in one of your modes in the last 30 days."))
                return
            import tempfile
            import time as _t
            path = os.path.join(tempfile.gettempdir(), "pad_mode_crashes.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("Crashes in your modes, sent by machines whose owners share them (last 30 days)\n\n")
                for r in rows:
                    f.write("=== %s  %s  %s\n%s\n\n" % (
                        _t.strftime("%Y-%m-%d %H:%M", _t.localtime(r.get("at") or 0)), r.get("game") or "",
                        (r.get("mode") or "").split(" (")[0], r.get("body") or ""))
            self.ctx.loop.post(lambda: open_in_text_viewer(path))
        threading.Thread(target=run, daemon=True, name="pad-maker-crashes").start()
        return True

    def _card_image(self, key, title):
        """A card image picked for Load from / Save from a card image (PAD-432), or ""."""
        path = self.window.ask_open(key, title, [("Card images", "*.raw *.img"),
                                                 ("All files", "*.*")])
        return os.path.normpath(path) if path else ""

    def _card_file(self, image, tmp, box):
        """``(path, about, notes)`` of :func:`.mode_from_card.card_modes_file`, or None after
        saying why in a message box titled ``box``. The image is opened OFF the UI loop
        (:func:`..shellx_common.off_loop`): a card on a sleeping share or a cloud placeholder
        must not freeze the app while it answers."""
        from pinball_decryptor.plugins.stern import mode_from_card as MFC
        from ..shellx_common import off_loop
        try:
            return off_loop(self.ctx, MFC.card_modes_file, image, tmp)
        except (MP.ModeProjectError, OSError) as e:
            compat.messagebox.showinfo(box, str(e).rstrip(".") + ".")
            return None

    @rpc
    def load_card(self, image=None):
        """Load from a card image... (PAD-432): the modes of a card the app put modes on, straight
        into this project - another version, model or custom image of the game included - as Load
        from a file loads them, each matched to this card's shots. A card written since PAD-432
        carries them whole; an older one gives back what its mode files hold, and the message
        says what did not come back. Returns the report, or None."""
        if not self.project():
            return None
        image = os.path.normpath(str(image)) if image else self._card_image(
            "modes_card", "Load modes from a card image")
        if not image:
            return None
        import tempfile
        with tempfile.TemporaryDirectory(prefix="pad-card-modes-") as tmp:
            got = self._card_file(image, tmp, "Load modes")
            if got is None:
                return None
            path, about, notes = got
            self._say("modes on %s%s" % (os.path.basename(image), ", made for %s" % about["label"]
                                         if about.get("label") else ""))
            for line in notes:
                self._say("from %s: %s" % (os.path.basename(image), line))
            return self.load_file(path, _from=image, _notes=notes, _made_for=about.get("label", ""))

    @rpc
    def save_card(self, image=None):
        """Save a card image's modes to a file... (PAD-432): the modes on a card the app put modes
        on, as one file Load from a file brings into any project (:func:`load_card` without
        loading). Returns the file's path, or None."""
        image = os.path.normpath(str(image)) if image else self._card_image(
            "modes_card", "Save the modes of a card image to a file")
        if not image:
            return None
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory(prefix="pad-card-modes-") as tmp:
            got = self._card_file(image, tmp, "Save modes")
            if got is None:
                return None
            path, about, notes = got
            dest = self.window.ask_save(
                "modes_file", "Save the modes of %s to a file" % os.path.basename(image),
                initialfile=os.path.basename(path), filetypes=[("PAD modes", "*.zip")],
                defaultextension=".zip")
            if not dest:
                return None
            try:
                shutil.copyfile(path, dest)
            except OSError as e:
                compat.messagebox.showinfo("Save modes", str(e))
                return None
        self._say("saved the modes of %s to %s" % (os.path.basename(image), dest))
        if notes:
            compat.messagebox.showinfo("Save modes", "Saved to %s.\n\n%s" % (
                os.path.basename(dest), "\n".join(n[0].upper() + n[1:] + "." for n in notes)))
        return dest

    @rpc
    def load_file(self, path=None, _from=None, _notes=(), _made_for=""):
        """Load from a file... (PAD-281): the modes in a zip Save to a file... wrote are added
        to this project, each matched to this card's shots as Copy to... matches them. A
        message box sums it up. Returns the report, or None. PAD-432: ``_from`` is the card
        image :func:`load_card` read the file from (the words name it), ``_notes`` what did not
        come back from it, ``_made_for`` the card its modes were made for."""
        project = self.project()
        if not project:
            return None
        self._save_if_edited()
        if not path:
            path = self.window.ask_open("modes_file", "Load modes from a file",
                                        filetypes=[("PAD modes", "*.zip"), ("All files", "*.*")])
        if not path:
            return None
        from ...plugins.stern import coop_play as _CP
        if not _from and _CP.file_about(path) is not None:                 # PAD-1053: co-op settings, not modes
            return self.coop_settings_load(path)
        shown = os.path.basename(_from or path)
        # PAD-402 (DragonRR): a mode of the file named as one here with other contents is a
        # collaborator's version of it: asked about, each one replacing or not, mine saved first
        conflicts, same = MP.share_conflicts(path, project)
        replace, skip, backup = set(), set(same), None
        if conflicts:
            n = len(conflicts)
            got = self.window.ask_conflicts(
                "Load modes", "%d mode%s in %s %s the folder name of a mode here, with other "
                "contents. Tick the ones the file's should replace, or answer for all of them. "
                "Keep both loads the file's beside yours under a new name."
                % (n, "" if n == 1 else "s", shown, "has" if n == 1 else "have"),
                [{"id": c["slug"], "what": "%s (modes/%s)" % (c["file"], c["slug"]),
                  "mine": "%s, changed %s" % (c["here"], c["changed"]) if c["changed"]
                  else c["here"],
                  "theirs": "%s, saved %s" % (c["file"], c["saved"]) if c["saved"]
                  else c["file"]} for c in conflicts],
                backup_label="Save my modes to a backup file before replacing any",
                buttons=[{"id": "cancel", "label": "Cancel"},
                         {"id": "copies", "label": "Keep both"},
                         {"id": "skip", "label": "Skip conflicts"},
                         {"id": "replace", "label": "Replace all"},
                         {"id": "pick", "label": "Replace ticked only", "style": "primary"}])
            if got is None:
                return None
            choice, replace, want_backup = got
            if choice != "copies":
                skip |= {c["slug"] for c in conflicts} - replace
            if replace and want_backup:
                backup = MP.backup_path(project, path)
                try:
                    MP.export_modes(project, backup)
                except (MP.ModeProjectError, OSError) as e:
                    compat.messagebox.showinfo("Load modes", "Your modes could not be saved to "
                                               "a backup file, so nothing was loaded: %s" % e)
                    return None
                # PAD-1602: no second zip of the same modes, and only the newest few kept
                from ...core import project_backups as PB
                kept_as = PB.settle(backup, PB.keep_of(getattr(getattr(self.window, "app", None), "_settings", None)))
                backup = kept_as["path"]
                self._say("%s before loading %s" % (
                    "your modes were already saved as they are in %s" % backup if kept_as["same"]
                    else "saved every mode to %s" % backup, shown))
                if kept_as["pruned"]:
                    self._say("removed %d older backup%s from %s (%s)" % (
                        len(kept_as["pruned"]), "" if len(kept_as["pruned"]) == 1 else "s",
                        MP.BACKUP_DIR, ", ".join(kept_as["pruned"])))
        try:
            report = MP.import_modes(path, project, replace=replace, skip=skip)
        except (MP.ModeProjectError, OSError) as e:
            compat.messagebox.showinfo("Load modes", str(e))
            return None
        kept = len(skip - set(same))
        tail = ""
        if same:
            tail += " %d mode%s in the file %s already here as %s." % (
                len(same), "" if len(same) == 1 else "s", "is" if len(same) == 1 else "are",
                "it is" if len(same) == 1 else "they are")
        if kept:
            tail += " %d of yours %s kept as %s." % (kept, "was" if kept == 1 else "were",
                                                     "it was" if kept == 1 else "they were")
        if backup:
            tail += " Your modes from before are saved in %s." % os.path.join(
                MP.BACKUP_DIR, os.path.basename(backup))
        if report is None:
            compat.messagebox.showinfo("Load modes", "Nothing was loaded from %s.%s"
                                       % (shown, tail))
            return None
        for line in report.lines():
            self._say("loaded from %s: %s" % (shown, line))
        got = [m for m in report.modes if m.new_slug]
        if got and got[0].state == MP.COPY_CODE:
            self.refresh(select_code=got[0].new_slug)
        else:
            self.refresh(select=got[0].new_slug if got else None)
        words = "Loaded %d mode%s from %s%s." % (len(got), "" if len(got) == 1 else "s", shown,
                                                  ", made for %s" % _made_for if _made_for else "") + tail
        if _notes:
            words += " " + " ".join(n[0].upper() + n[1:] + "." for n in _notes)
        if report.of(MP.COPY_TO_FIX):
            words += (" Open each one marked below and pick again what %s does not have."
                      % report.label)
        compat.messagebox.showinfo("Load modes", words + "\n\n" + "\n".join(
            line.replace("open it there and pick again", "pick again")
            for line in report.lines()))
        return report.to_json()

    def delete_mode(self, slug):
        MP.delete_mode(self.project(), slug)
        self._say("deleted modes/%s" % slug)
        if slug == self._slug:
            self._slug, self._spec = None, None
        self.refresh()

    def forget_reset(self, assets_dir, kinds):
        """PAD-569 Reset…: modes reset deletes the modes folder; an edit waiting to be
        saved must not write a mode back into it."""
        if "modes" not in kinds:
            return
        if self._save_job is not None:
            self.ctx.loop.after_cancel(self._save_job)
            self._save_job = None
        self._dirty = False
        self._slug, self._spec, self._code_slug = None, None, None
        self.set(notes={})

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self.forget_reset("", ("modes",))
        for ns in ("jjp", "spk", "pb", "bof", "apm", "dpm", "s1m", "cgm", "pgm"):
            setattr(self, "_%s_file" % ns, "")
        self._unread = True

    def refresh_after_revert(self):
        """PAD-569 Reset…: the modes folder may be gone; list what is there now."""
        self.refresh()

    @rpc
    def delete(self):
        if self._code_slug:
            return self._delete_code(self._code_slug)
        if self._slug is None:
            return False
        name = self._spec.name if self._spec else self._slug
        if compat.messagebox.askyesno("Delete mode",
                                      "Delete %s, with its picture, clip and sound?" % name):
            if self._save_job is not None:
                self.ctx.loop.after_cancel(self._save_job)
                self._save_job = None
            self._dirty = False
            self.delete_mode(self._slug)
            return True
        return False

    # ------------------------------------------------------------------
    # code modes (modes written in C against the Mode SDK)
    # ------------------------------------------------------------------
    def code_modes_words(self, project):
        from ...plugins.stern import code_modes as CM
        try:
            code = CM.list_code(project) if project else []
        except CM.CodeModeError as e:
            return str(e)
        if not code:
            return ("No code modes in this project. New code mode… starts one from the SDK's "
                    "template.")
        from ...plugins.stern import video_mode_build as VMB
        code = [(s, c) for s, c in code if not VMB.is_video(project, s)]   # PAD-1660: built video modes
        if not code:
            return ("No code modes in this project. New code mode… starts one from the SDK's "
                    "template.")
        parts = []
        for slug, spec in code:
            parts.append(self._code_words_one(spec))
        return ("Code modes: %s. Try it and Write carry each one's own clip, picture, music and "
                "calls; edit a mode in modes/<folder>/<folder>.c." % "; ".join(parts))

    @staticmethod
    def _code_words_one(spec):
        clips = spec.clip_list() if hasattr(spec, "clip_list") else ([("start", spec.clip)] if spec.clip else [])
        have = [w for w, on in (("%d clips" % len(clips) if len(clips) > 1 else "clip", clips),
                                ("picture", spec.screen_art), ("music", spec.music)) if on]
        if spec.calls:
            have.append("%d call(s)" % len(spec.calls))
        if have:                                    # the HUD is built by Write, not cut: only beside assets
            if getattr(spec, "hud", None):
                have.insert(1 if clips else 0, "its HUD")
            return "%s (%s)" % (spec.name, ", ".join(have))
        return "%s (the game's own sounds)" % spec.name

    def _refresh_code_modes(self, project):
        self.set(code_words=self.code_modes_words(project), cut_ok=bool(project),
                 copy_ok=bool(project) and bool(self._slugs or self._code_list))

    def _refresh_port_targets(self, project):
        """PAD-396: Port to..., beside Copy to...: the known projects whose card is this game's other
        model (the Pro beside the Premium/LE), and the word for that model on the button."""
        targets, shown = [], False
        if project and self._card_bound and self._profile is not None:
            shown = bool(MP.model_of_key(self._profile.key))
            from ...core import project_registry
            settings = getattr(self.app, "_settings", None) or {}
            folders = [e.get("folder") for e in project_registry.entries(settings)]
            try:
                targets = MP.port_targets(project, folders)
            except Exception:                               # noqa: BLE001
                targets = []
        words = {m for _f, _w, m in targets}
        word = words.pop() if len(words) == 1 else ""
        self.set(port_targets=[{"folder": f, "label": w} for f, w, _m in targets], port_word=word,
                 port_shown=shown, port_ok=bool(project) and bool(self._slugs or self._code_list))

    def _show_code(self, slug):
        """The code mode ``slug`` in the editor's place: its Code and Assets panes."""
        from ...plugins.stern import code_modes as CM
        project = self.project()
        self._save_if_edited()
        self._slug, self._spec = None, None
        self._code_slug = slug
        self._set_editor_state(False)
        try:
            spec = CM.load(project, slug)
            err = ""
        except (OSError, ValueError) as e:
            spec, err = None, str(e)
        folder = MP.mode_folder(project, slug)
        src = CM.source_path(project, slug)
        data = {"slug": slug, "source": src, "folder": folder, "error": err,
                "trigger": ("/dump/%s.start" % slug) if MT.code_trigger_name(slug) else "",
                "name": slug.upper()}
        if spec is not None:
            problems = []
            try:
                problems = CM.validate(spec, folder)
            except Exception:                               # noqa: BLE001
                problems = []
            files = {}
            for key, name in (("art", spec.screen_art), ("clip", spec.clip), ("music", spec.music)):
                path = os.path.join(folder, name) if name else ""
                files[key] = path if path and os.path.isfile(path) else ""
            clips = []                                     # hud-layers: a clip per cue
            for cue, name in spec.clip_list():
                path = os.path.join(folder, name) if name else ""
                clips.append({"cue": cue, "file": name, "path": path if path and os.path.isfile(path) else ""})
            calls = []
            for cue, wav, prio in spec.call_list():
                path = os.path.join(folder, wav) if wav else ""
                calls.append({"cue": cue, "wav": wav, "priority": prio,
                              "path": path if path and os.path.isfile(path) else ""})
            try:
                words = CM.describe(slug, spec, prof=self._profile)
            except Exception:                               # noqa: BLE001
                words = ""
            data.update(
                name=spec.name, seconds=spec.seconds, screen=bool(spec.screen),
                screen_art=spec.screen_art, words_on_art=bool(spec.words_on_art),
                panel_color=spec.panel_color, title_color=spec.title_color, clip=spec.clip,
                laid_out=self._laid_out(spec),
                music=spec.music, calls=calls, clips=clips, hud=dict(spec.hud or {}), files=files, describe=words,
                summary=self._code_words_one(spec),
                game_modes=self._code_game_modes(spec),                       # PAD-363
                status=("Cannot be built for this card yet: " + self._refusal()
                        if self._refusal() else
                        "Ready to build." if not problems
                        else "To fix before it can be built: " + " ".join(problems)),
                has_assets_file=os.path.isfile(os.path.join(folder, CM.ASSETS_FILE)))
        self._add_blocks(data, project, slug)
        self._game_mode = None
        self.set(code=data, status="", save_state="", game_mode=None)
        self._publish_notes(slug)
        self._grey_what_the_title_cannot(False)
        self._publish_rows()

    # ------------------------------------------------------------------
    # PAD-232: modes made of blocks (a code mode whose C its blocks.json makes)
    # ------------------------------------------------------------------
    def _blocks_choices(self):
        """What the block editor's boxes offer on the shown title: its shots, the events its
        port reports (with the start and end lists' words) and the callouts."""
        p = self._shown or self._profile
        shots = [n for n, _m in p.shots] if p is not None else list(self._shot_names)
        events = [{"name": n, "label": MP.EVENT_LABELS.get(n, n)} for n in (p.events or ())]             if p is not None else []
        callouts = [{"role": r, "label": label} for r, label in BM.CALLOUT_ROLES.items()]
        if p is not None:
            roles = {getattr(p, "callout_ten_seconds", None), getattr(p, "callout_time_up", None)}
            callouts += [{"id": number, "label": "%s (%d)" % (label, number)}
                         for label, number in MP.callout_choices(p) if number and number not in roles]
        # PAD-373: the form's choice about the game's own modes, and the title's modes to tick
        gms = self._game_mode_rows(p) if p is not None else []
        stack_why = p.why_not("stack") if p is not None else ""
        # PAD-374: why the mode's own clips, sounds or music cannot be carried here ("" = they can)
        why_clip = (p.why_not("clip") or "") if p is not None else ""
        why_sound = (p.why_not("own_sound") or self._own_extra_why(p)) if p is not None else ""
        why_music = why_sound or self._own_music_why(p)
        # PAD-375: the HUD is built into Godzilla's slide-outs scene (code_modes' build); elsewhere a
        # blocks mode with a HUD runs with nothing at the edges
        hud = p is None or bool(p.can("screen") and (p.lcd("hud") or "").endswith(MA.HUD_SCENE))
        return {"shots": shots, "events": events, "callouts": callouts, "light": BM.show_choices(),
                "title": p.label if p is not None else "",
                "why_clip": why_clip, "why_sound": why_sound, "why_music": why_music,
                "hud": hud, "icons": list(BM.HUD_ICONS),
                "game_modes": gms,
                "game_modes_default": [i for i, _n, on in getattr(p, "game_modes", ()) if on] if p is not None else [],
                "game_rules": [n for _i, n in getattr(p, "game_rules", ())] if p is not None else [],   # PAD-398
                "give_way_off": ("Not on this game: " + stack_why) if stack_why else "",
                "own_game_off": ("" if p is None or getattr(p, "own_game", False) else    # PAD-1400
                                 "Not on this game yet: the app has not found where %s adds its own points, makes "
                                 "its calls and starts its modes, so a mode cannot switch them off." % p.label),
                "kickbacks": bool(p is not None and getattr(p, "kickbacks", False)),    # PAD-1406: the Kickbacks block
                "toys": [{"name": n, "label": lab, "actions": list(acts)}                  # PAD-1406: the Move block
                         for n, lab, acts in (getattr(p, "toys", ()) or ())] if p else [],
                # PAD-2681: the drop target blocks: what a mode can reset, and which have a coil that knocks them down
                "drops": [{"name": n, "label": lab, "targets": t, "knock": k,
                           "names": list(dict(getattr(p, "drop_names", ()) or ()).get(n, ()))}     # PAD-2739
                          for n, lab, t, k in (getattr(p, "drop_targets", ()) or ())] if p else [],
                # PAD-1406: the ball device block: the game's locks and scoops, for a mode that is the whole game
                "devices": [{"name": n, "label": lab} for n, lab in (getattr(p, "ball_devices", ()) or ())] if p else [],
                # PAD-1406: the Fire block: the game's own one-shot devices, for a mode that is the whole game
                "pulses": [{"name": n, "label": lab} for n, lab in (getattr(p, "pulse_coils", ()) or ())] if p else [],
                # PAD-1406: the Flippers block, for a mode that is the whole game (pm_flippers)
                "flippers_off": ("" if p is None or getattr(p, "flippers", False) else
                                 "Not on this game yet: the app has not found where %s switches its flippers off "
                                 "and on." % p.label),
                # PAD-2682: the Pop bumpers block: the game's own pop bumpers, by name
                "pops": list(getattr(p, "pop_bumpers", ()) or ()) if p is not None else [],
                "pops_off": ("" if p is None or getattr(p, "pop_bumpers", ()) else
                             "This game has no pop bumpers." if getattr(p, "no_pops", False) else
                             "Not on this game yet: the app has not found how %s fires its pop bumpers." % p.label),
                # PAD-2742: the spinning disc block: how many ways it turns here
                "disc_dirs": getattr(p, "disc_dirs", 0) if p is not None else 0,
                "disc_off": "" if p is None or getattr(p, "disc_dirs", 0) else "This game has no spinning disc.",
                # PAD-2741: the Slingshots block, the same way (every game has slingshots)
                "slings": list(getattr(p, "slingshots", ()) or ()) if p is not None else [],
                "slings_off": ("" if p is None or getattr(p, "slingshots", ()) else
                               "Not on this game yet: the app has not found how %s fires its slingshots." % p.label),
                # PAD-395: the mechanisms its blocks may hold here, and why the blocks are greyed if not
                "mechs": [{"name": n, "label": lab} for n, lab in self._blocks_mechs(p).items()],
                "mechs_off": self._blocks_mechs_off(p),
                "scoop_off": ("Not on this game: " + p.why_not("scoop")) if p is not None and not p.can("scoop")
                             else "" if p is not None else "No card picked yet.",
                # PAD-392: the shield targets, and the game's own feature that turns them back while it counts
                "shield_off": ("Not on this game: " + p.why_not("shield")) if p is not None and not p.can("shield")
                              else "" if p is not None else "No card picked yet.",
                "shield_feature": getattr(p, "shield_rule", "") if p is not None else "",
                # PAD-589: the building, and the game's own feature it waits on
                "building_off": ("Not on this game: " + p.why_not("building")) if p is not None
                                and not p.can("building") else "" if p is not None else "No card picked yet.",
                # PAD-420: the mechanisms this machine does not have: their blocks are left out of the palette
                "absent": list(getattr(p, "absent", ()) or ()) if p is not None else [],
                # PAD-826: spare switch inputs ("in") / driver outputs ("out") a block may use here ([] = neither)
                "spare": list(getattr(p, "spare", ()) or ()) if p is not None else [],
                # PAD-414: the shaker - the game's own shakes a block can play, and why the blocks are greyed if not
                "shaker_off": ("Not on this game: " + p.why_not("shaker")) if p is not None and not p.can("shaker")
                              else "" if p is not None else "No card picked yet.",
                "shakes": [{"name": n, "label": lab} for n, lab in getattr(p, "shakes", ())] if p is not None else [],
                # PAD-474: the game's own longest shake per strength (0: a strength it never shakes at)
                "shake_max": list(getattr(p, "shake_max_ms", ()) or ()) if p is not None else [],
                # PAD-418: the game's own light shows a block may play, and why the block is greyed if none
                "game_shows": self._game_show_rows(p) if p is not None else [],
                "show_numbers": int(getattr(p, "show_numbers", 0) or 0) if p is not None else 0,   # PAD-1476
                "game_shows_off": ("Not on this game: " + p.why_not("shows")) if p is not None and not p.can("shows")
                                  else "" if p is not None else "No card picked yet.",
                # PAD-436: the game's own mini-wizards a block may hand over, and why the block is greyed if none
                "game_wizards": ([{"name": n, "film": film} for n, film in getattr(p, "game_wizards", ())]
                                 if p is not None and p.can("wizard") else []),
                "wizard_shot": getattr(p, "wizard_shot", "") if p is not None else "",
                "wizard_lights": list(getattr(p, "wizard_lights", ()) or ()) if p is not None else [],   # PAD-473
                "wizard_claims": bool(getattr(p, "wizard_claims", False)) if p is not None else False,
                # PAD-503: the inserts a Light the mode at block may light beside its shot's (a villain's)
                "inserts": list(getattr(p, "inserts", ()) or ()) if p is not None else [],
                # PAD-2521: the shots and the named lights of one color: a block turns them on or off, no color
                "one_colour_shots": list(getattr(p, "white_shots", ()) or ()) if p is not None else [],
                "one_colour": list(getattr(p, "one_colour", ()) or ()) if p is not None else [],
                # PAD-615: the game's challenges a script may take the place of ([] = none on this game)
                "challenges": (list(getattr(p, "challenges", ()) or ())
                               + ([BM.CHALLENGE_NEW] if getattr(p, "challenge_menu", 0) else [])) if p is not None else [],
                # PAD-706: the battle selection's slots a script may take the place of ([] = none on this game)
                "roster": list(getattr(p, "roster", ()) or ()) if p is not None else [],
                # PAD-710: the game's own modes a script may run in the place of ([] = none on this game)
                "places": ([{"id": i, "name": nm, "counts": bool(c)} for i, nm, c in getattr(p, "places", ()) or ()]
                           if p is not None else []),
                # PAD-747: the game's own modes a When the player has completed script may count ([] = none on this game)
                "done": ([{"id": i, "name": nm, "main": i < MP.DONE_EXTRA} for i, nm in getattr(p, "done_modes", ()) or ()]
                         if p is not None and p.can("done") else []),
                # PAD-521: the game's own status bar a mode's name, colour and clock can go in (Bond LE)
                "status_bar": bool(getattr(p, "status_bar", False)) if p is not None else False,
                # PAD-889: the game's own Bond Women multiplier a value block can read (Bond LE / Pro)
                "bond_women": bool(getattr(p, "bond_women", False)) if p is not None else False,
                # PAD-547: an info line is a screen of its own, so it goes on every title that takes screens
                "info_line": p is None or bool(p.can("screen")),
                # PAD-600: the project's other blocks modes, whose light a Put out the light of block may put out
                "modes": [{"slug": s, "name": n} for s, n in self._blocks_modes() if s != self._code_slug],
                # PAD-1668: the project's video modes a Play video mode block plays ({slug, name, phases})
                "videos": self._video_modes(),
                # PAD-1401: the names the project's other modes run under: one of them a layer may run inside
                "my_modes": self._my_mode_names(),
                "game_wizards_off": ("Not on this game: " + p.why_not("wizard")) if p is not None and not p.can("wizard")
                                    else "" if p is not None else "No card picked yet.",
                "block_off": ("" if gms or p is None else
                              "Not on this game yet: the app has not found where %s starts its own modes, so a "
                              "mode cannot keep them from starting; set to hold them off, it gives way to them "
                              "instead." % p.label)}

    def _my_mode_names(self):
        """PAD-1401: the names the project's other modes run under (what the runtime matches a mode's ``inside``
        against): a blocks mode's C title, a form mode's name. The one being edited is left out."""
        project = self.project()
        if not project:
            return []
        out = []
        for s, n in self._code_list:
            if s == self._code_slug or not BM.is_blocks(project, s):
                continue
            try:
                out.append(MT._c_title(BM.load(project, s).get("name") or s.upper(), s))
            except (OSError, ValueError, BM.BlocksError):
                continue
        try:
            specs, _broken = MP.list_modes(project)
        except OSError:
            specs = []
        out += [str(getattr(sp, "name", "") or "") for _s, sp in specs]
        return sorted({n.strip() for n in out if n and n.strip()}, key=str.lower)

    def _video_modes(self):
        """PAD-1668: ``[{slug, name, phases}]`` of the project's video modes (the Video modes tab's), by name."""
        project = self.project()
        if not project:
            return []
        out = []
        for slug in sorted(BM.project_videos(os.path.join(MP.modes_dir(project), "x")) or ()):
            try:
                with open(os.path.join(MP.modes_dir(project), slug, "video_mode.json"), encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            out.append({"slug": slug, "name": str(doc.get("title") or slug),
                        "phases": [str(ph.get("title") or ph.get("id") or "") for ph in doc.get("phases") or []]})
        return NO.by_name(out, lambda v: v["name"])

    def _blocks_modes(self):
        """PAD-600: ``[(slug, name)]`` of the project's modes made of blocks, in the Modes list's order (PAD-2265)."""
        project = self.project()
        if not project:
            return []
        return NO.by_name([(s, n) for s, n in self._code_list if BM.is_blocks(project, s)], lambda x: x[1])

    @staticmethod
    def _blocks_mechs(p):
        """PAD-395: ``{name: label}`` of the mechanisms a blocks mode may hold on title ``p`` - the magnet
        and the port's proven held coils, as the form's Magnet and Other mechanisms (PAD-381)."""
        out = {}
        if p is None:
            return out
        if p.can("magnet"):
            out["magnet"] = "magnet"
        if p.can("coils"):
            out.update(p.held_coils)
            # PAD-1406: the coils only a mode that is the whole game may hold (the checks say so elsewhere)
            out.update((n, lab + " (whole game)") for n, lab in getattr(p, "own_game_coils", ()) or ())
        return out

    @staticmethod
    def _blocks_mechs_off(p):
        """PAD-395: why no Hold block can be used on title ``p`` ("" when one can)."""
        if p is None:
            return "No card picked yet."
        if p.can("magnet") or (p.can("coils") and p.held_coils):
            return ""
        return "Not on this game: " + (p.why_not("magnet") or p.why_not("coils"))

    def _blocks_check(self, program, folder=None, marks=None):
        """``(problems, notes)`` of a program on the shown title (its shots, events and mechanisms),
        its own clips and sounds looked for in ``folder``. PAD-2223: ``marks``, a list, is given
        ``{"text", "paths", "kind"}`` for each, the rows of the Blocks page it is about (kind problem or note)."""
        p = self._shown or self._profile
        modes = [s for s, _n in self._blocks_modes()] if self.project() else None                     # PAD-600
        pm = []
        problems = BM.problems(program, folder=folder, modes=modes, marks=pm, **BM.card_checks(p))   # PAD-658: one list
        if self._code_slug and self.project() and self._blocks_own_challenge(program):   # PAD-615 round 3
            problems += self._own_challenge_problems(blocks=(self._code_slug, program)).get(self._code_slug, [])
        nm = BM.note_marks(program)                                                           # PAD-2223
        if modes and any(m["text"] == BM.NOTHING_STARTS for m in nm) \
                and BM.started_by(self.project(), modes, self._code_slug):   # PAD-2304: another of the modes starts it
            nm = [m for m in nm if m["text"] != BM.NOTHING_STARTS]
        if modes:                                                                             # PAD-2266
            nm += [{"paths": [["vars", i]], "text": text}
                   for i, text in BM.start_clashes(self.project(), modes, self._code_slug, program)]
        scripts = [sc for sc in program.get("scripts") or [] if isinstance(sc, dict)]
        if (p is not None and getattr(p, "roster", ()) and not getattr(p, "roster_counts", False)
                and any((s.get("hat") or {}).get("kind") == "battle" for s in scripts)):
            nm.append({"paths": [["scripts", si, "hat"] for si, sc in enumerate(scripts)
                                 if (sc.get("hat") or {}).get("kind") == "battle"],
                       "text": "On %s the pick counts only toward the player's city: the game does not count the mode "
                               "as its battle (no Completed, no city win), and its end lights the ramps again."
                               % p.label})   # PAD-706
        counts = {i: c for i, _nm, c in getattr(p, "places", ()) or ()} if p is not None else {}
        for si, sc in enumerate(scripts):                                                        # PAD-710
            h = sc.get("hat") or {}
            if h.get("kind") == "game_mode" and BM._int_ok(h.get("mode"), 0, BM.PLACE_MAX - 1)                     and int(h["mode"]) in counts and not counts[int(h["mode"])]:
                nm.append({"paths": [["scripts", si, "hat"]], "text": "On %s the mode runs in the place of the game's "
                           "%s but does not count as it: the app does not know this build's mode framework."
                           % (p.label, BM.place_name(h))})
        if marks is not None:
            marks.extend(dict(m, kind="problem") for m in pm if m["paths"])
            marks.extend(dict(m, kind="note") for m in nm if m["paths"])
        return problems, [m["text"] for m in nm]

    def _add_blocks(self, data, project, slug):
        """A code mode made of blocks: its program, what is wrong with it, and the C it makes,
        for the block editor in the code pane's place."""
        if not BM.is_blocks(project, slug):
            data["blocks"] = None
            return
        try:
            program = BM.load(project, slug)
        except (OSError, ValueError) as e:
            data["blocks"] = {"error": "Its blocks could not be read: %s" % e}
            return
        program, mine = self._mine_open("stern", slug, program)   # PAD-2711
        self._watch_opened(slug, program)               # PAD-2338
        from ...plugins.stern import code_modes as CM
        marks = []
        problems, notes = self._blocks_check(program, MP.mode_folder(project, slug), marks)
        try:
            with open(CM.source_path(project, slug), "r", encoding="utf-8", errors="replace") as f:
                c_text = f.read()
        except OSError:
            c_text = ""
        data["blocks"] = {"program": program, "problems": problems, "notes": notes, "marks": marks,   # PAD-2223
                          "summary": BM.summary(program), "c": c_text,
                          "var_uses": BM.var_uses(project, self._blocks_modes(), slug, [   # PAD-2269; PAD-2567: C modes too
                              (s, n, CM.source_path(project, s)) for s, n in self._code_list
                              if not BM.is_blocks(project, s)]),
                          "choices": dict(self._blocks_choices(), mine=mine)}
        if not self._refusal():
            data["status"] = ("Ready to build." if not problems else
                              "To fix before it can be built: " + " ".join(problems))
        data["summary"] = BM.summary(program)

    @rpc
    def new_blocks_mode(self, name, shots=None):
        """New mode ▸ Blocks: a mode made of blocks, from a starter program on the card's shots (``shots``: in this
        order, its start shot and jackpot first)."""
        if not self.project():
            self._tryit_note(MP.NO_PROJECT_HELP)
            return None
        if not name or not str(name).strip():
            return None
        why = self._refusal()
        if why:
            self._tryit_note(why)
            return None
        return self._make_blocks_mode(name, shots)

    def _make_blocks_mode(self, name, shots=None, program=None):
        """The mode made and opened: *program*, or the starter on *shots*. Its slug, or None."""
        self._save_if_edited()
        p = self._shown or self._profile
        if shots is None:
            shots = [n for n, _m in p.shots] if p is not None else list(self._shot_names)
            taken = MP.start_shots_taken(self.project())    # PAD-666: start on a shot no other mode starts on
            shots = [n for n in shots if n not in taken] + [n for n in shots if n in taken]
        try:
            slug, _path = BM.new_blocks_mode(self.project(), str(name).strip(), shots=shots, program=program)
        except (MT.TryItError, OSError) as e:
            self._tryit_note(str(e))
            return None
        self.stamp_code_title(self.project(), slug, p.key if p is not None else "")
        self._say("made modes/%s: a mode made of blocks" % slug)
        self.refresh(select_code=slug)
        return slug

    @rpc
    def blocks_example(self, name, dirs=None, wait=False):
        """New mode ▸ Blocks ▸ the blocks example: TARGET RUSH on the card's own shots (PAD-675), the only one."""
        p = self._shown or self._profile
        if name != BM.BASIC_EXAMPLE or p is None:
            self._tryit_note("%s is not a blocks example for %s." % (name, p.label if p is not None else "this card"))
            return False
        spec = MP.blank_spec(p, name, taken=MP.start_shots_taken(self.project()))
        first = [spec.start_shot] + [s for s in spec.scoring_shots if s != spec.start_shot]
        return bool(self.new_blocks_mode(name, shots=first + [n for n, _m in p.shots if n not in first]))

    def show_changed(self, keys, deed):
        """PAD-2671: the mode an agent changed, opened. False: it is not there any more."""
        sel = deed.get("sel") or {}
        if sel.get("maker"):
            m = self.get(sel["maker"]) or {}
            if m.get("open") == sel["file"]:
                return True
            if not any(r.get("file") == sel["file"] for r in m.get("modes") or []):
                return False
            getattr(self, sel["maker"] + "_open")(sel["file"])
            return True
        if not sel:
            return True
        now = self.get("sel") or {}
        if (now.get("slug"), now.get("kind")) == (sel["slug"], sel["kind"]):
            return True
        if not any(r.get("slug") == sel["slug"] for r in self.get("rows") or []):
            return False
        self.select(sel["slug"], sel["kind"])
        return True

    @rpc
    def blocks_save(self, slug, program):
        """The block editor changed the program of ``slug``: save it, write its C again, and
        say what is wrong with it now. Only the open mode's blocks are saved."""
        project = self.project()
        if not project or slug != self._code_slug or not BM.is_blocks(project, slug):
            return None
        if not isinstance(program, dict):
            return None
        try:
            program = self._mine_saved("stern", slug, program)      # PAD-2711
            BM.save(project, slug, program)
        except (OSError, ValueError) as e:
            self._tryit_note("%s could not be saved: %s" % (slug, e))
            return None
        self._watch_opened(slug, program)               # PAD-2338
        self._refresh_list()
        c = self.get("code") or {}
        b = c.get("blocks") or {}
        for s in (slug, *self._mine_others):            # PAD-2711: the modes a changed block of the user's own is in too
            self._live_blocks_saved(project, s)         # PAD-2704: into the running game with it
        return {"problems": b.get("problems", []), "notes": b.get("notes", [])}

    @rpc
    def blocks_playfield(self):
        """PAD-612: what the Playfield view draws for the shown title: the game's own playfield picture off the
        project's card (a data: URL, "" with ``why`` when there is none) and the port's inserts on it, each with the
        shots it lights for. ``{"art", "w", "h", "why", "inserts": [{name, x, y, mono, shots}], "aim", "game", "lens", "look"}``:
        ``mono`` a single-colour insert, ``lens`` the colours the user gave them ({name: "#rrggbb"}), ``look`` the
        Real LEDs / All RGB switch (insert_colours, PAD-668)."""
        return self._playfield_of(self._shown or self._profile)

    def _playfield_of(self, p):
        from pinball_decryptor.plugins.stern import playfield_art as PA
        from ..shellx_common import off_loop
        out = {"art": "", "w": 0, "h": 0, "why": "", "inserts": []}
        if p is None:
            out["why"] = "No card picked yet."
            return out
        out.update(self._playfield_marks(p))
        game = p.game_dir
        # PAD-668: the single-colour inserts' own colours and the Real LEDs / All RGB switch, shared with the
        # emulator's playfield window
        out["game"], out["lens"], out["look"] = game, IC.table(game), IC.look()
        out["cvd"] = IC.cvd_preview()                   # PAD-1589: the color-blind preview, the window's too
        card, _via = self._title_card(self.project())
        # PAD-623: the project's card first, then any other card of this game the app was pointed at, then the
        # picture kept from an earlier read - a moved or deleted card still shows the playfield
        images = self._playfield_cards(card, game)
        try:
            data, where = off_loop(self.ctx, PA.game_art, images, game)
        except OSError as e:
            data, where = None, str(e)
        if data:
            import base64
            out["w"], out["h"] = PA.png_size(data)
            out["art"] = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
        elif card is None or not card.image:
            out["why"] = "The project has no card to read the playfield picture from."
        elif card.game_dir != game:
            out["why"] = "The project's card is another game's (%s)." % (card.game_dir or "not read")
        else:
            out["why"] = "No playfield picture: %s." % str(where).rstrip(".")
        return out

    def _playfield_marks(self, p):
        """The inserts of a title's playfield with the shots they mark, and where its shots are made from."""
        from pinball_decryptor.plugins.stern import playfield_art as PA
        port = p.port if os.path.isabs(p.port) else os.path.join(MP.PORTS_DIR, p.port)
        out = {"inserts": []}
        for i in PA.insert_places(port):
            # ``own``: the colour a one-colour insert's NAME says ("TOP GI-BLU (x10)"), its colour until the user
            # sets one (PAD-1144); "" = white
            out["inserts"].append({"name": i["name"], "x": i["x"], "y": i["y"], "mono": i["mono"], "full": i["full"],
                                   "own": (IC.named_colour(i["name"]) or "") if i["mono"] else "",
                                   "shots": PA.insert_shots(p, i["shot"])})
        out["aim"] = PA.shot_flippers(p.game_dir)       # PAD-2564: the flippers, for the path to a picked shot
        return out

    @rpc
    def blocks_insert_colour(self, game, name, colour):
        """PAD-668: one single-colour insert's own colour set ("#rrggbb") or put back to white (None), in the table
        the emulator's playfield window reads too. Returns the game's table."""
        return IC.set_colour(game, name, colour)

    @rpc
    def blocks_cvd_preview(self, preset):
        """PAD-1589: the color-blind preview ("", "red_green", "blue_yellow"), shared with the emulator's playfield
        window."""
        return IC.set_cvd_preview(preset)

    @rpc
    def blocks_insert_look(self, look):
        """PAD-668: the Real LEDs / All RGB switch, shared with the emulator's playfield window."""
        return IC.set_look(look)

    #: the remembered card paths (Settings' path history) a playfield picture may be read from
    PLAYFIELD_HISTORY = ("extract_input", "write_original", "partition_image", "compare_a", "compare_b")

    def _playfield_cards(self, card, game):
        """PAD-623: card images of ``game`` to read its playfield picture from, best first: the project's card, the
        "Try it on" card, then the cards the app was pointed at before whose Stern name or earlier read says
        ``game``. Never opens an image."""
        out = []
        if card is not None and card.image and card.game_dir == game:
            out.append(card.image)
        var = self._export("emulate_card_var")
        paths = [((var.get() if var is not None else "") or "").strip().strip('"')]
        history = getattr(self.window, "path_history", None)
        for field in self.PLAYFIELD_HISTORY:
            try:
                paths += list(history(field) or ()) if history else []
            except Exception:                               # noqa: BLE001 - a history is a nicety
                continue
        for path in paths:
            if not path or path in out:
                continue
            got = MP.card_from_name(path)
            if not got[0]:
                got = MP.probed_card_title(path) or (None, None)
            if got[0] == game:
                out.append(path)
        return out

    @rpc
    def blocks_script(self, program):
        """PAD-614: the Script tab's text: ``program`` (the page's blocks.json) as a script, the settings left at
        their defaults left out. ``{"text"}``."""
        from pinball_decryptor.plugins.stern import mode_script as MS
        return {"text": MS.to_script(BM.normalize(program), defaults=BM.normalize({}))}

    @rpc
    def blocks_save_text(self, text, name=""):
        """PAD-2570: *text* (an open mode's script, any maker's) into a text file the user names; its path."""
        path = self.window.ask_save("blocks_text", "Save this mode as text", initialfile=_safe_name(str(name or "")) + ".txt",
                                    filetypes=[("Text files", "*.txt"), ("All files", "*.*")], defaultextension=".txt")
        if not path:
            return None
        if not os.path.splitext(path)[1]:
            path += ".txt"
        try:
            with open(path, "w", encoding="utf-8", newline=os.linesep) as f:   # Notepad's own line ends on Windows
                f.write(str(text or "").rstrip("\n") + "\n")
        except OSError as e:
            compat.messagebox.showinfo("Save as text", "The file could not be saved: %s" % e)
            return None
        self.toast("Saved %s" % os.path.basename(path), "ok")
        return path

    @rpc
    def blocks_read_script(self, text):
        """PAD-614: the program typed script text is, for the Script tab to put in place of the blocks (one step of
        the mode's history): ``{"program"}``, or ``{"error", "line"}`` saying what is wrong and on which line."""
        from pinball_decryptor.plugins.stern import mode_script as MS
        try:
            return {"program": BM.normalize(MS.from_script(str(text or "")))}
        except MS.ScriptError as e:
            return {"error": str(e), "line": e.line}
        except (ValueError, TypeError, RecursionError, MemoryError) as e:   # literal_eval on something odd
            return {"error": "this text could not be read: %s" % e, "line": 0}

    @rpc
    def blocks_pick(self, what, taken=()):
        """PAD-374: "+ Clip…", "+ Sound…" and "Music…" in the block editor: pick a video or a
        WAV, copy it into the open blocks mode's folder and return ``{"name", "file", "path"}``
        (the name its blocks call it by, from the file's, none of ``taken``) for the page to add
        to the program; None when nothing was picked or it cannot be carried here."""
        project, slug = self.project(), self._code_slug
        if not project or not slug or not BM.is_blocks(project, slug):
            return None
        if what == "monster":                       # PAD-707: its picture on the selection screen, as monster.png
            return self._blocks_pick_monster(project, slug)
        ch = self._blocks_choices()
        why = {"clip": ch["why_clip"], "sound": ch["why_sound"], "music": ch["why_music"],
               "bed": ch["why_music"]}.get(what)                                   # PAD-658: another music bed
        if why is None:
            return None
        if why:
            self._say("%s: %s" % ({"clip": "A clip of its own", "sound": "A sound of its own",
                                   "music": "Its own music", "bed": "Another music bed"}[what], why))
            return None
        if what == "clip":
            path = self.window.ask_open("modes_file", "Choose a clip for the mode", self.VIDEO_TYPES)
        else:
            path = self.window.ask_open("modes_file", "Choose the mode's music" if what == "music"
                                        else "Choose another music bed for the mode" if what == "bed"
                                        else "Choose a sound for the mode", [("WAV sounds", "*.wav")])
        if not path:
            return None
        stem, ext = os.path.splitext(os.path.basename(path))
        ext = ext.lower()
        if what == "clip" and ext not in BM.VIDEO_EXTS:
            self._say("%s is not a video the build can cut a clip from." % os.path.basename(path))
            return None
        if what != "clip" and ext != ".wav":
            self._say("%s is not a WAV sound." % os.path.basename(path))
            return None
        name = "music" if what == "music" else BM.media_name(stem, taken)
        folder = MP.mode_folder(project, slug)
        dest = ("music_" + name if what == "bed" else name) + ext
        n = 2
        while os.path.isfile(os.path.join(folder, dest)) and not _same_file(path, os.path.join(folder, dest)):
            dest = "%s_%d%s" % (name, n, ext)
            n += 1
        try:
            os.makedirs(folder, exist_ok=True)
            if not _same_file(path, os.path.join(folder, dest)):
                _bring_in(path, os.path.join(folder, dest))  # Simon (2026-12-04): no hidden personal data
        except OSError as e:
            self._say("%s could not be copied into the mode's folder: %s" % (os.path.basename(path), e))
            return None
        self._say("modes/%s: copied %s in as %s" % (slug, os.path.basename(path), dest))
        return {"name": name, "file": dest, "path": os.path.join(folder, dest)}

    def _blocks_pick_monster(self, project, slug):
        """PAD-707: Picture… on a new monster's battle hat: a PNG copied into the mode's folder as ``monster.png`` (the
        build draws its page and tile from it); ``{"file"}`` or None."""
        from pinball_decryptor.plugins.stern import more_kaiju as MK
        path = self.window.ask_open("modes_file", "Choose the monster's picture", [("PNG pictures", "*.png")])
        if not path:
            return None
        try:
            from PIL import Image
            with Image.open(path) as im:
                im.verify()
        except Exception:
            self._say("%s is not a picture the build can read." % os.path.basename(path))
            return None
        folder = MP.mode_folder(project, slug)
        dest = os.path.join(folder, MK.PICTURE_FILE)
        try:
            os.makedirs(folder, exist_ok=True)
            if not _same_file(path, dest):
                _bring_in(path, dest)  # Simon (2026-12-04): no hidden personal data
        except OSError as e:
            self._say("%s could not be copied into the mode's folder: %s" % (os.path.basename(path), e))
            return None
        self._say("modes/%s: copied %s in as %s (its picture on the battle selection screen)" % (slug, os.path.basename(path),
                                                                                MK.PICTURE_FILE))
        return {"name": "monster", "file": MK.PICTURE_FILE, "path": dest}

    @rpc
    def blocks_to_code(self):
        """Edit as C: the open blocks mode keeps the C its blocks made and becomes a code mode - ONE WAY (PAD-611):
        C cannot be read back into blocks, so the question says so, and keeping the blocks is what Enter and Escape
        answer."""
        slug = self._code_slug
        project = self.project()
        if not slug or not BM.is_blocks(project, slug):
            return False
        name = (self.get("code") or {}).get("name") or slug
        answer = compat.ctx().dialogs.message(
            "warning", "Edit as C: a one-way step",
            "Turn %s into C for good? This is a one-way step: once it is C, the Modes tab can't turn it back "
            "into blocks." % name,
            [{"id": "yes", "label": "Turn it into C"}, {"id": "no", "label": "Keep the blocks", "style": "primary"}],
            default="no",
            detail="Its C file stays as the blocks made it, and from then on you change the C yourself. A copy of "
                   "the blocks is kept in its folder (blocks.json.bak), but changes you make to the C never go back "
                   "into it. To try C and keep this mode as blocks, press Duplicate first and turn the copy into C.")
        if answer != "yes":
            return False
        BM.detach(project, slug)
        self._say("modes/%s is a code mode now, for good (Edit as C is one way); its blocks are in blocks.json.bak" % slug)
        self._refresh_list()
        self.open_path(os.path.join(MP.mode_folder(project, slug), slug + ".c"))
        return True

    @rpc
    def new_code_mode(self, name):
        """New code mode…: the page asked "What is the mode called?"."""
        if not self.project():
            self._tryit_note(MP.NO_PROJECT_HELP)
            return None
        if not name or not str(name).strip():
            return None
        why = self._refusal()
        if why:
            self._tryit_note(why)
            return None
        self._save_if_edited()
        try:
            slug, path = self.make_code_mode(str(name).strip())
        except (MT.TryItError, OSError) as e:
            self._tryit_note(str(e))
            return None
        self.refresh(select_code=slug)
        self.open_path(path)
        return path

    @rpc
    def open_code(self):
        """Open the selected code mode's C file with the OS opener."""
        if not self._code_slug:
            return False
        from ...plugins.stern import code_modes as CM
        self.open_path(CM.source_path(self.project(), self._code_slug))
        return True

    @rpc
    def code_text(self):
        """PAD-614: the selected code mode's C, for the editor on its Code page: ``{"text", "error"}``."""
        if not self._code_slug:
            return {"text": "", "error": "No mode written in C is open."}
        from ...plugins.stern import code_modes as CM
        try:
            with open(CM.source_path(self.project(), self._code_slug), encoding="utf-8", errors="replace") as f:
                return {"text": f.read(), "error": ""}
        except OSError as e:
            return {"text": "", "error": "Its C could not be read: %s" % e}

    @rpc
    def code_save(self, text):
        """PAD-614: the editor's text written over the selected code mode's C (whole, then put in place); the mode
        is read again so its summary and checks follow. ``{"ok", "error"}``."""
        if not self._code_slug:
            return {"ok": False, "error": "No mode written in C is open."}
        from ...plugins.stern import code_modes as CM
        slug = self._code_slug
        path = CM.source_path(self.project(), slug)
        tmp = path + ".saving"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(str(text or ""))
            os.replace(tmp, path)
        except OSError as e:
            return {"ok": False, "error": "It could not be saved: %s" % e}
        try:
            self._show_code(slug)
        except Exception:                                   # noqa: BLE001 - the file is saved; the page shows what it can
            pass
        return {"ok": True, "error": ""}

    # PAD-2221: the mode maker's own notes on a mode: notes.md in its folder, never read by the build
    def _publish_notes(self, slug):
        project = self.project()
        text = MN.read_notes(MN.notes_path(MP.mode_folder(project, slug))) if project and slug else ""
        self.set(notes={"slug": slug or "", "text": text})

    @rpc
    def notes_save(self, text, slug=""):
        """The Notes page's text, written as the open mode's notes (its folder's notes.md). *slug* is the mode it
        was typed for: one opened since is left alone. Nothing is built again. ``{"ok", "error", "notes"}``."""
        open_slug = self._code_slug or self._slug
        project = self.project()
        if not project or not open_slug or (slug and slug != open_slug):
            return {"ok": False, "error": "That mode is not open.", "notes": ""}
        res = MN.save(MN.notes_path(MP.mode_folder(project, open_slug)), text)
        self.set(notes={"slug": open_slug, "text": res["notes"]})
        return res

    @rpc
    def open_sdk_doc(self):
        self.open_path(self.sdk_doc())
        return True

    @rpc
    def open_mpf_doc(self):
        """PAD-1410: MPF_PORTING.md, the guide to porting a game written in MPF, opened as MODE_SDK.md is."""
        self.open_path(self.mpf_doc())
        return True

    @rpc
    def open_limits_doc(self):
        """"What a mode can and can't do": the Tips window on this tab, at that
        section (PAD-386: never MODE_LIMITS.md in another app)."""
        from ..help_content import MODES_LIMITS_TITLE
        from ..tips_render import slug
        self.ctx.bus.publish("open_dialog", name="tips",
                             props={"tab": self.key, "anchor": slug(MODES_LIMITS_TITLE)})
        return True

    def _duplicate_code(self, slug):
        why = self._refusal()
        if why:
            compat.messagebox.showinfo("Duplicate mode", why)
            return None
        try:
            new_slug, _path = MT.duplicate_code_mode(self.project(), slug)
        except (MT.TryItError, OSError) as e:
            compat.messagebox.showinfo("Duplicate mode", str(e))
            return None
        self._say("duplicated %s as modes/%s" % (slug, new_slug))
        self.refresh(select_code=new_slug)
        return new_slug

    def _delete_code(self, slug):
        name = (self.get("code") or {}).get("name") or slug
        if not compat.messagebox.askyesno(
                "Delete mode", "Delete %s, with its code, picture, clip and sounds?" % name):
            return False
        try:
            MT.delete_code_mode(self.project(), slug)
        except (MT.TryItError, OSError) as e:
            compat.messagebox.showinfo("Delete mode", str(e))
            return False
        self._say("deleted modes/%s" % slug)
        self._code_slug = None
        self.refresh()
        return True

    def _post_refresh_code(self, select_code=None):
        def again():
            if self.project():
                self.refresh(select_code=select_code) if select_code else self._refresh_list()
        self.ctx.loop.post(again)

    def _refresh_list(self):
        """The list and the code-mode words again, without reopening the open mode."""
        project = self.project()
        found, _broken = MP.list_modes(project) if project else ([], [])
        if self._slug is not None and self._slug not in dict(found):
            self.refresh()
            return
        self._slugs = [s for s, _ in found]
        self._found = dict(found)
        if self._slug is not None and self._spec is not None:
            self._found[self._slug] = self._spec
        self._at_cap = bool(project) and len(found) >= MP.MAX_MODES
        self._new_ok = bool(project) and len(found) < MP.MAX_MODES
        self._ex_ok = bool(project)
        self._code_list = [(s, n) for s, kind, n in (MT.list_all(project) if project else [])
                           if kind == "code"]
        self._refresh_code_modes(project)
        if self._code_slug and self._code_slug not in [s for s, _n in self._code_list]:
            self.refresh()
            return
        if self._slug is None and self._code_slug is None and (self._slugs or self._code_list):
            self.refresh()                   # nothing was open and there is something now
            return
        if self._code_slug:
            self._show_code(self._code_slug)
        self._show_cap(project, len(self._slugs))
        self._publish_rows()

    # ------------------------------------------------------------------
    # Try it: the footer's calls
    # ------------------------------------------------------------------
    @rpc
    def tryit(self):
        return bool(self.on_try())

    @rpc
    def check_game(self):
        return bool(self.on_check())

    @rpc
    def start_now(self):
        return self.on_start_now() is not None

    @rpc
    def end_now(self):
        return self.on_end_now() is not None

    @rpc
    def goto_emulate(self):
        if self.window.service("emulate") is not None:
            self.window.select_tab("emulate")
        return True

    def _show_emu(self, quiet=False):
        """The footer's "Try it on" box (the Emulate tab's own card, ``emulate_card_var``)
        and what that card is next to the project's."""
        card_var = self._export("emulate_card_var")
        emu = self._emu()
        card = (card_var.get() if card_var is not None else "") or ""
        if not card:
            st = self._emulate_state() if not quiet else None
            card = (st or {}).get("card") or card
        card = card.strip().strip('"')
        verdict, kind, tip = self._card_verdict(card)
        self.set(emu={"have": emu is not None and callable(getattr(emu, "launch_with", None)),
                      "box": card_var is not None, "up": self._running_fn(),
                      "busy": False, "card": card, "verdict": verdict,
                      "verdict_kind": kind, "verdict_tip": tip})

    _verdict_cache = (None, None)

    def _card_verdict(self, card):
        """A short word on the card Try it would boot, next to the one the project was made
        from (mode_project.project_cards). Never opens an image."""
        project = self.project()
        key = (project, card)
        if self._verdict_cache[0] == key:
            return self._verdict_cache[1]
        out = ("", "", "")
        if card and project:
            try:
                made_for, run = MP.project_cards(project, card)
            except Exception:                               # noqa: BLE001
                made_for, run = None, None
            if not os.path.isfile(card):
                out = ("not found", "err", "There is no file at %s." % card)
            elif SPK2.is_package_name(card):
                # PAD-1644: Stern's game code download extracts, but no mode runs on it
                out = ("game code, not an SD card image", "err", SPK2.not_a_card_words(card))
            # parity: dispatch, a Spike 3 card is told apart from a Spike 2 card
            elif S3.is_spike3_card(card) and self._spike3_no_port(card, run):
                # PAD-1269/1272: a Spike 3 card (a quick partition-table peek) takes modes
                # once the app knows how to run them on its game build: until then, the
                # tab says so rather than letting Try it find out
                out = ("a Spike 3 card, no modes for its build yet", "info",
                       self._spike3_no_port(card, run))
            elif made_for is not None and made_for.image and \
                    os.path.normcase(os.path.abspath(made_for.image)) == \
                    os.path.normcase(os.path.abspath(card)):
                out = ("the project's own card", "ok", "")
            elif (run is not None and not run.game_dir and made_for is not None
                  and made_for.game_dir):
                # a renamed image: read which game it is from its own index, off the loop
                self._probe_try_on(card)
                return ("", "", "")
            elif made_for is not None and run is not None and made_for.game_dir and run.game_dir:
                if made_for.game_dir == run.game_dir and \
                        MP.version_key(made_for.version) == MP.version_key(run.version):
                    out = ("same game build, a different image", "info",
                           "The project was made from %s; Try it builds from it and boots this "
                           "image." % MP.file_name(made_for.image))
                else:
                    prof = self._profile
                    tip = ""
                    if prof is not None:
                        try:
                            MT.check_title(prof, run.game_dir, run.version)
                        except MT.TryItError as e:
                            tip = str(e)
                    out = ("another game build", "warn", tip)
        self._verdict_cache = (key, out)
        return out

    @staticmethod
    def _spike3_no_port(card, run):
        """PAD-1272: why the Spike 3 card *card* (*run*: its title, as project_cards read it)
        cannot take modes yet - its build has no port - or "" when it can (or its build
        cannot be read from its name: the verdict then goes on as for any card)."""
        game_dir, version = ((run.game_dir, run.version) if run is not None and run.game_dir
                             else (MP.card_from_name(card) or ("", "")))
        if not game_dir or MP.profile_for_card(game_dir, version, arch="a64") is not None:
            return ""
        return MP.no_port_words(MP.title_label(game_dir, version))

    _try_on_probing = None

    def _probe_try_on(self, card):
        """The "Try it on" card's title from its own index (a renamed image), once per path,
        on a worker (it opens the image, read-only); the verdict is asked again after."""
        if self._try_on_probing is None:
            self._try_on_probing = set()
        if card in self._try_on_probing or MP.probed_card_title(card) is not None:
            return
        self._try_on_probing.add(card)

        def work():
            try:
                MP.probe_card_title(card)
            except Exception:                               # noqa: BLE001
                pass
            self._verdict_cache = (None, None)
            self.ctx.loop.post(self._show_emu)
        threading.Thread(target=work, daemon=True, name="modes-try-on-probe").start()

    def _set_try_on(self, path):
        var = self._export("emulate_card_var")
        if var is not None:
            var.set(path)
        self._show_emu()

    @rpc
    def browse_card(self):
        var = self._export("emulate_card_var")
        path = self.window.ask_open(
            "emulate_card", "Pick a Spike 2 card image",
            [("Card images", "*.raw *.img"), ("All files", "*.*")],
            initialdir=self.window._initialdir_for(var.get() if var is not None else ""))
        if path:
            self._set_try_on(os.path.normpath(path))
        return path

    # ------------------------------------------------------------------
    # From a film (item 142): the page's dialog over a FilmCutForm
    # ------------------------------------------------------------------
    _FILM_TEXT = ("film", "start", "length", "sound_start", "sound_length", "still_at", "crop")
    _FILM_BOOL = ("take_clip", "take_sound", "take_still")

    # PAD-2485: the same dialog cuts for another maker's mode: ``target`` is that maker's page
    # (webui/modes_share.py), which gets the cut in place of the Stern mode that is open.
    def film_start(self, form, folder, status, target=None):
        self._film_close()
        self._film_seq += 1
        self._film = {"form": form, "folder": folder, "seq": self._film_seq, "job": None,
                      "tokens": {}, "target": target}
        self.set(film=None)
        self._film_publish(info="", status=status, error=False, preview="", busy=False)
        if form.film:
            self.film_probe()

    def _film_apply(self, film, result):
        (film.get("target") or self.apply_film_cut)(result)

    @rpc
    def film_open(self, take):
        """The "From a film" dialog for the open mode, on the film and times it last used."""
        if self._spec is None or not self._open_project or not self.get("editor_on"):
            return False
        self._save_if_edited()
        form = FCD.FilmCutForm.from_spec(self._spec, take)
        self.film_start(form, MP.mode_folder(self._open_project, self._slug),
                        "The mode keeps only the cut, never the film.")
        return True

    def _film_publish(self, **kw):
        if self._film is None:
            self.set(film=None)
            return
        f = self._film["form"]
        cur = dict(self.get("film") or {})
        cur.update({"film": f.film, "start": f.start, "length": f.length, "crop": f.crop,
                    "take_clip": f.take_clip, "take_sound": f.take_sound,
                    "take_still": f.take_still, "sound_same": f.sound_same,
                    "sound_start": f.sound_start, "sound_length": f.sound_length,
                    "still_at": f.still_at, "max": int(FCD.FC.MAX_SECONDS),
                    "seq": self._film["seq"], "options": getattr(f, "options", None),
                    "moment": getattr(f, "moment", "")})
        cur.update(kw)
        self.set(film=cur)

    def _film_field(self, key, value):
        if self._film is None:
            return
        f = self._film["form"]
        if key in self._FILM_TEXT:
            setattr(f, key, "" if value is None else str(value))
        elif key in self._FILM_BOOL:
            setattr(f, key, bool(value))
        elif key == "sound_same":
            f.sound_same = bool(value) if isinstance(value, bool) else value == "same"
        elif key == "moment" and hasattr(f, "set_moment"):
            f.set_moment(value)
        else:
            return
        self._film_publish()

    def _film_run(self, kind, fn, done):
        """Run ``fn`` on a worker; its answer comes back on the UI loop, dropped when a newer
        request of the same kind (or another dialog) has superseded it."""
        film = self._film
        if film is None:
            return None
        token = film["tokens"].get(kind, 0) + 1
        film["tokens"][kind] = token
        seq = film["seq"]

        def land(ok, value):
            cur = self._film
            if kind != "cut" and (cur is None or cur["seq"] != seq
                                  or cur["tokens"].get(kind) != token):
                return
            done(ok, value)

        def work():
            try:
                value = fn()
                ok = True
            except Exception as e:                          # noqa: BLE001
                value, ok = e, False
            self.ctx.loop.post(land, ok, value)
        t = threading.Thread(target=work, daemon=True, name="modes-film-" + kind)
        t.start()
        return t

    def _ffmpeg_fn_for_film(self):
        return self._ffmpeg_fn if self._ffmpeg_fn is not None else self._find_ffmpeg

    @staticmethod
    def _find_ffmpeg():
        from ...core.audio import find_ffmpeg
        return find_ffmpeg()

    def _film_sync(self, fields):
        """The page's copy of the dialog's fields into the form (the Tk dialog's sync())."""
        if self._film is None or not isinstance(fields, dict):
            return
        f = self._film["form"]
        for key in self._FILM_TEXT:
            if key in fields:
                setattr(f, key, "" if fields[key] is None else str(fields[key]))
        for key in self._FILM_BOOL:
            if key in fields:
                setattr(f, key, bool(fields[key]))
        if "sound_same" in fields:
            f.sound_same = bool(fields["sound_same"])
        if "moment" in fields and hasattr(f, "set_moment"):
            f.set_moment(fields["moment"])
        f.film = (f.film or "").strip()

    @rpc
    def film_choose(self, fields=None):
        if self._film is None:
            return None
        self._film_sync(fields)
        f = self._film["form"]
        start = os.path.dirname(f.film or "") or None
        path = self.window.ask_open("modes_film", "Choose a film", FCD.FILM_TYPES,
                                    initialdir=start)
        if path:
            f.film = path
            self._film_publish()
            self.film_probe()
        return path

    @rpc
    def film_probe(self, fields=None):
        if self._film is None:
            return False
        self._film_sync(fields)
        self._film_publish()
        form = self._film["form"].snapshot()
        form.film = (form.film or "").strip()
        if not form.film:
            return False
        self._film_publish(info="Reading the film…")
        ffmpeg = self._ffmpeg_fn_for_film()
        self._film_run("probe", lambda: form.describe_film(ffmpeg()),
                       lambda ok, value: self._film_publish(info=value if ok else str(value)))
        return True

    @rpc
    def film_preview(self, fields=None):
        if self._film is None:
            return False
        self._film_sync(fields)
        form = self._film["form"].snapshot()
        self._film_publish(status="Drawing the frame at the start…", error=False)
        ffmpeg = self._ffmpeg_fn_for_film()
        box = (480, 270)
        tmp = self._tmpdir()
        self._preview_rev += 1
        n = self._preview_rev

        def draw():
            image = form.preview(ffmpeg(), box)
            path = os.path.join(tmp, "film-%d.png" % n)
            image.save(path)
            return form.start.strip(), path

        def done(ok, value):
            if not ok:
                self._film_publish(status=str(value), error=True)
                return
            start, path = value
            self._film_publish(preview=path,
                               status="The frame at %s, as the clip will show it." % start,
                               error=False)
        self._film_run("preview", draw, done)
        return True

    @rpc
    def film_cut(self, fields=None):
        film = self._film
        if film is None or film.get("job") is not None:
            return False
        self._film_sync(fields)
        form = film["form"].snapshot()
        job = {"state": "cutting", "lock": threading.Lock()}
        film["job"] = job
        self._film_publish(busy=True, status="Cutting… a clip takes a few seconds.", error=False)
        folder = film["folder"]
        ffmpeg = self._ffmpeg_fn_for_film()

        def cut():
            stage = FCD.stage_folder()
            try:
                result = form.apply(stage, ffmpeg())
                with job["lock"]:
                    if job["state"] == "cancelled":
                        return None
                    job["state"] = "committing"
                return FCD.commit_cut(result, folder)
            finally:
                FCD.discard_stage(stage)

        def done(ok, value):
            with job["lock"]:
                state, job["state"] = job["state"], None
            cur = self._film
            closed = cur is None or cur.get("job") is not job
            if closed:
                if ok and value is not None and state == "committing":
                    self._film_apply(film, value)
                return
            cur["job"] = None
            if not ok:
                self._film_publish(busy=False, status=str(value), error=True)
                return
            self._film = None
            self.set(film=None)
            if value is not None:
                self._film_apply(film, value)
        self._film_run("cut", cut, done)
        return True

    @rpc
    def film_close(self):
        self._film_close()
        return True

    def _film_close(self):
        film = self._film
        if film is None:
            return
        job = film.get("job")
        if job is not None:
            with job["lock"]:
                if job["state"] == "cutting":
                    job["state"] = "cancelled"
        self._film = None
        self.set(film=None)

    @staticmethod
    def _film_cut_into(spec, result):
        if result.get("clip_file"):
            spec.clip, spec.clip_file = "file", result["clip_file"]
        if result.get("end_sound"):
            spec.end_sound = result["end_sound"]
        if result.get("screen_art"):
            spec.screen_art = result["screen_art"]
        for key in FCD.PROVENANCE:
            if key in result:
                setattr(spec, key, result[key])

    def apply_film_cut(self, result):
        """Make a cut the mode's clip, end sound and picture, with where each came from, and
        save. A cut made for a mode that is no longer open goes into THAT mode's file."""
        folder = result.get("mode_folder") or ""
        here = (MP.mode_folder(self._open_project, self._slug)
                if self._open_project and self._slug else "")
        if folder and os.path.normcase(os.path.abspath(folder)) != \
                os.path.normcase(os.path.abspath(here or "")):
            path = os.path.join(folder, MP.MODE_FILE)
            if os.path.isfile(path):
                spec = MP.load(path)
                self._film_cut_into(spec, result)
                MP.save(os.path.dirname(os.path.dirname(folder)), os.path.basename(folder), spec)
            return
        if self._spec is None:
            return
        self._loading = True
        try:
            if result.get("clip_file"):
                self.f["clip"] = "file"
            if result.get("end_sound"):
                self.f["end_mode"] = "file"
            if result.get("screen_art"):
                self.f["art_mode"] = "file"
        finally:
            self._loading = False
        self._publish_form()
        self._film_cut_into(self._spec, result)
        self._say("%s: %s" % (self._spec.name, result.get("summary") or "cut from a film"))
        self.save_now()

    # ------------------------------------------------------------------
    # the game's own modes (item 145): a dialog on the web
    # ------------------------------------------------------------------
    def _SM(self):
        from ...plugins.stern import stock_modes as SM
        return SM

    def _stock_set(self, **kw):
        st = dict(self.get("stock") or {})
        st.update(kw)
        self.set(stock=st)

    def _stock_build_for(self, project):
        """The game's own modes of the shown card: what reading it found (a hand table, or
        one worked out on this machine), else the table for the project's recorded build."""
        tr = self._title_read
        if tr is not None and getattr(tr, "stock_build", None) is not None:
            return tr.stock_build
        return self._SM().table_for_project(project) if project else None

    def _known_builds_words(self):
        labels = [MP.title_label(b.game, b.version) for b in self._SM().tables()]
        if not labels:
            return ""
        return " (it knows %s)" % (labels[0] if len(labels) == 1
                                   else ", ".join(labels[:-1]) + " and " + labels[-1])

    def _caption(self, num):
        """The operator menu's own words for a setting (the Defaults tab's), in title case, or
        "" when the card's read did not give them."""
        tr = self._title_read
        cap = ((getattr(tr, "captions", None) or {}).get(num.adj_name, "")
               if num.is_adjustment or num.kind == "adj" else "")
        return _title_case(cap) if cap else ""

    def _number_words(self, build, num):
        """A number's label under its mode's name: an operator setting's menu caption, else
        its words; one that starts with the mode's own name (``AD_MODE_DRIVE_MY_CAR_TIMER``
        -> "Mode Drive My Car Timer"), which the list and the page already say, keeps only
        "Timer"."""
        label = self._caption(num) or build.row_label(num)
        mode = build.mode_name(num.mode_id)

        def flat(t):
            return re.sub(r"[^a-z0-9 ]", "", t.lower())
        for head in ("mode %s " % flat(mode), "%s " % flat(mode)):
            if flat(label).startswith(head) and len(flat(label)) > len(head):
                n = len(head.split())
                rest = " ".join(label.split()[n:])
                if rest:
                    return rest[:1].upper() + rest[1:]
        return label

    def _stock_row(self, build, num, settings, rec, other_build):
        SM = self._SM()
        staged = None
        if num.is_adjustment and num.adj_name in settings:
            staged = settings[num.adj_name]
        elif num.is_word and not other_build and num.row_key in rec["values"]:
            staged = rec["values"][num.row_key]
        stock = "?" if num.value is None else SM.display(build, num, num.value)
        if not num.editable:
            value = stock
        else:
            value = SM.display(build, num, int(staged)) + "  ●" if staged is not None else stock
        row = {"key": num.row_key, "mode_id": num.mode_id, "mode": build.mode_name(num.mode_id),
               "number": self._number_words(build, num), "value": value, "stock": stock,
               "current": SM.display(build, num, int(staged)) if staged is not None else stock,
               "where": _where_words(num), "changed": staged is not None,
               "readonly": not num.editable, "why": _why_words(num),
               "hint": self._stock_hint(num)}
        if num.kind == "path" and num.editable:
            # item 159: a tank position is picked by shot name, not typed as a number
            row["choices"] = [{"value": str(v), "label": label}
                              for v, label in SM.path_choices(build, num, rec["values"])]
            row["raw"] = str(int(staged) if staged is not None else num.value)
        return row

    def _stock_hint(self, num):
        """What a number is, in words, with where it lives for whoever wants it (the row's
        tooltip and the dialog's note): the setting's name, the program address."""
        if not num.editable:
            return "%s. %s" % (num.where_text()[:1].upper() + num.where_text()[1:],
                               num.why_read_only()[:1].upper() + num.why_read_only()[1:] + ".")
        if num.is_adjustment:
            rng = num.adj_range
            cap = self._caption(num)
            return ("An operator setting%s (%s)%s: the same number as on the Defaults tab. A "
                    "machine still on the game's default takes the new one when it boots."
                    % (" the menu calls %s" % cap.upper() if cap else "", num.adj_name,
                       ", %d to %d" % rng if rng else ""))
        return "One word in the game program (%s)%s." % (
            num.where(), "; it is shared by %d modes, so changing it changes all of them"
            % num.shared if num.shared else "")

    def refresh_stock_modes(self):
        SM = self._SM()
        keep = (self.get("stock") or {}).get("sel")
        self._stock_rows = {}
        self._stock_order = []
        project = self.project()
        build = self._stock_build_for(project)
        self._stock_build = build
        if not project:
            self._stock_set(msg="Open or extract a card project first (Extract tab) - changes "
                                "to the game's own modes are saved in it.",
                            rows=[], on=False, sel=None, note="", value="", row_on=False,
                            choices=None)
            self._after_stock()
            return
        if build is None:
            pb = SM.project_build(project)
            what = (MP.title_label(pb[0], pb[1]) if pb else
                    (self.get("title_label") or "this project's game"))
            if self._no_port == self.READING_WORDS:
                msg = ("Reading the game's own rules from the card (see above): its modes are "
                       "listed here when that is done.")
            else:
                msg = ("The app doesn't know the timers and awards of %s's own modes yet%s."
                       % (what, self._known_builds_words()))
            self._stock_set(msg=msg, rows=[], on=False, sel=None, note="", value="",
                            row_on=False)
            self._after_stock()
            return
        rec = SM.staged_for(project, build)
        from ...core import staged_changes
        settings = staged_changes.load(project).get(SM.SETTINGS_KEY) or {}
        other_build = rec["build"] not in (None, build.id)
        seen_adj = set()
        rows = []
        for num in build.numbers:
            if not num.is_player_facing:
                continue
            if num.kind == "adj":
                if num.adj_name in seen_adj:
                    continue
                seen_adj.add(num.adj_name)
            rows.append(self._stock_row(build, num, settings, rec, other_build))
            self._stock_rows[num.row_key] = num
            self._stock_order.append(num.row_key)
        n_changed = sum(1 for r in rows if r["changed"])
        msg = ("%s: %d number(s) of the game's own modes. %s" % (
            MP.title_label(build.game, build.version), len(self._stock_rows),
            "%d change(s) staged for the next Write." % n_changed if n_changed else
            "Nothing changed - every number is the game's own."))
        if other_build and rec["values"]:
            msg += (" %d change(s) were staged for %s, not this card, and are not written."
                    % (len(rec["values"]), rec["build"]))
        sel = keep if keep in self._stock_rows else None
        caveat = self._stock_caveat()
        self._stock_set(msg=msg + (" " + caveat if caveat else "") + " Rename a mode on the "
                        "Text tab.", rows=rows, on=True, sel=sel, n_changed=n_changed)
        self._on_stock_select(sel)
        self._after_stock()

    def _stock_caveat(self):
        """The table's own caveat on its numbers (a program the app has not seen from Stern,
        or a card this app changed read through its original's table), or ""."""
        tr = self._title_read
        notes = [str(n) for n in (getattr(tr, "stock_notes", None) or ())]
        keep = [n for n in notes if "seen from Stern" in n or "changed" in n]
        return " ".join(keep)

    # -- the game's own modes in the list, and a page for each ---------------------------
    def _game_ids(self):
        """The ids of the game's own modes the list shows, in the game's order: every one the
        card's read found. PAD-834 (Dustin): the list used to leave out a mode with nothing to
        change, so Iron Maiden showed no Two Minutes to Midnight; one like that now says so
        (:meth:`_game_changeable_ids`) and its page says why."""
        build = self._stock_build
        if build is None:
            return []
        return sorted(build.modes)

    def _game_changeable_ids(self):
        """The game's own modes with something to change here: a number the person can change,
        or a rule the card's port names (their page takes another shot or a rewrite in C)."""
        build = self._stock_build
        if build is None:
            return set()
        ids = {n.mode_id for n in build.numbers if n.is_player_facing and n.editable}
        return ids | self._port_rule_ids()

    def _port_rule_ids(self):
        """The ids of the game's rules the card's port names (``rule`` lines), when its runtime
        can take another shot for them or a rewrite; an empty set otherwise."""
        if not self.project():
            return set()
        try:
            from ...plugins.stern import stock_remap as SR
            port = self._remap_port()[0]
            if not port:
                return set()
            key = (port, os.path.getmtime(port))
            if self._rule_ids_cache[0] != key:
                ids = ({int(rid) for rid, _label, _v in SR.port_rules(port)}
                       if SR.port_can(port) else set())
                self._rule_ids_cache = (key, ids)
            return set(self._rule_ids_cache[1])
        except Exception:                                   # noqa: BLE001 - the list must never fail on it
            return set()

    _rule_ids_cache = (None, set())

    def _game_rows(self):
        build = self._stock_build
        if build is None:
            return []
        rows = {r["key"]: r for r in (self.get("stock") or {}).get("rows", [])}
        out = []
        can = self._game_changeable_ids()
        for mid in self._game_ids():
            mine = [r for r in rows.values() if r.get("mode_id") == mid]
            changed = sum(1 for r in mine if r["changed"])
            n = len(mine)
            out.append({"slug": str(mid), "kind": "game", "name": build.mode_name(mid),
                        "chip": "%d changed" % changed if changed else "",
                        "chip_tip": ("%d of its numbers are staged for the next Write"
                                     % changed) if changed else
                        "" if mid in can else
                        "Nothing of it to change here: the app found no timer, shot count or "
                        "award of it that it can change",
                        "bare": mid not in can, "n": n})
        return out

    def _after_stock(self):
        """The stock table changed: the list's group and the open game mode's page follow."""
        if self._game_mode is not None and self._game_mode not in self._game_ids():
            self._game_mode = None
            self.set(game_mode=None)
            self.refresh()
            return
        if self._game_mode is not None:
            self._publish_game_mode()
        self._publish_rows()

    def _show_game_mode(self, mode_id):
        """One of the game's own modes in the editor's place: its numbers, each with its
        stock value, a new value, Set and Stock; read-only ones greyed with the reason."""
        self._save_if_edited()
        self._slug, self._spec = None, None
        self._code_slug = None
        self._game_mode = mode_id
        self._set_editor_state(False)
        self.set(code=None, status="", save_state="", notes={})
        if mode_id in self._port_rule_ids():     # its Shots and Advanced sections
            self.refresh_stock_remap()
            self.refresh_stock_rewrite()
        self._how_kick()                         # PAD-1064: its clips and sounds, off the card
        self._publish_game_mode()
        self._publish_rows()

    def _publish_game_mode(self, note=None):
        build = self._stock_build
        mid = self._game_mode
        if build is None or mid is None:
            self.set(game_mode=None)
            return
        rows = [r for r in (self.get("stock") or {}).get("rows", []) if r.get("mode_id") == mid]
        cur = self.get("game_mode") or {}
        keep_note = cur.get("note", "") if cur.get("id") == mid else ""
        mode = build.modes.get(mid)
        n_edit = sum(1 for r in rows if not r["readonly"])
        rule = mid in self._port_rule_ids()
        if not rows and self._points_elsewhere(build):
            about = ("The app found no timer, ball save or other setting for this mode in the game program, so "
                     "there is no number of it to change here. This game keeps its points outside the program. "
                     "Its shots can still be changed, below." if rule else
                     "The app found no timer, ball save or other setting for this mode in the game program, so "
                     "there is no number of it to change here. This game keeps its points outside the program.")
        elif not rows and rule:
            about = ("The app found none of this mode's timers, shot counts or awards in the "
                     "game program. Its shots can still be changed, below.")
        elif not rows:
            about = ("The app found none of this mode's timers, shot counts or awards in the "
                     "game program, so there is nothing of it to change here.")
        elif not n_edit:
            about = "Every number of this mode is read-only here; each row says why."
        else:
            about = ("Type a new value and press Set. Write puts it on the card; Stock puts the "
                     "game's own value back.")
        caveat = self._stock_caveat()
        if caveat:
            about += " " + caveat
        self.set(game_mode={
            "id": mid, "name": build.mode_name(mid), "rows": rows, "rule": rule,
            "build": MP.title_label(build.game, build.version),
            "about": about, "starts": list(getattr(mode, "starts", []) or [])[:3],
            "how": self._how_for(build, mid),
            "follow": self._follow_for(build.mode_name(mid), mid),          # PAD-1537
            "note": keep_note if note is None else note,
            "n_changed": sum(1 for r in rows if r["changed"])})

    def _points_elsewhere(self, build):
        """Is the card a Spike 3 game whose program holds no points at all (its display files do, PAD-2001)?"""
        if any("award" in n.key or "score" in n.key for n in build.numbers):
            return False
        # parity: only Spike 3 games keep their points in the display's files
        return S3.is_spike3_card(self._how_card(self.project()))

    def _follow_id(self, name, mid):
        """PAD-1537: the id the runtime knows the game's mode by (the profile's follows), matched by its name, else the
        stock table's own id where the port names that one; None when a mode cannot run with it here."""
        follows = getattr(self._profile, "follows", ()) or ()
        want = (name or "").strip().lower()
        for i, nm, _e in follows:
            if nm.strip().lower() == want:
                return i
        return mid if any(i == mid for i, _nm, _e in follows) else None

    def _follow_for(self, name, mid):
        """PAD-1537: the game's mode page's Intro and outro: whether a mode of yours can run with it here, how its end
        is seen, and the modes of yours that do."""
        p = self._profile
        if p is None:
            return None
        fid = self._follow_id(name, mid)
        why = p.why_not("with")
        if not why and fid is None:
            why = ("A mode of yours cannot run with %s on this build: during a game the app can't tell when it "
                   "starts." % name)
        mine = []
        project = self.project()
        if project and fid is not None:
            try:
                listed = MP.list_modes(project)[0]
            except (MP.ModeProjectError, OSError):
                listed = []
            mine = [{"slug": slug, "name": spec.name} for slug, spec in listed
                    if MP.starts_on_with(spec) and MP._int_or_none(getattr(spec, "with_mode", -1)) == fid]
        ends = next((e for i, _nm, e in getattr(p, "follows", ()) or () if i == fid), "")
        return {"id": fid, "can": not why, "why": why, "ends": ends, "mine": mine}

    @rpc
    def intro_outro(self):
        """PAD-1537: a new mode of yours that runs with the game's mode on the page - its intro and outro - set up to
        score nothing and show nothing of its own, opened for its clips and sounds."""
        build, mid = self._stock_build, self._game_mode
        if build is None or mid is None or self._profile is None:
            return None
        name = build.mode_name(mid)
        f = self._follow_for(name, mid) or {}
        if not f.get("can"):
            compat.messagebox.showinfo("Intro and outro", f.get("why") or "Not on this game.")
            return None
        spec = self._blank_spec()
        spec.starts_on, spec.with_mode = "with_game", f["id"]
        spec.scoring_shots, spec.award = [], 0
        spec.seconds = 0 if f.get("ends") == "stop" else 30
        spec.screen = spec.lights = spec.countdown = False
        spec.game_modes = "stack"
        spec.clip, spec.clip_when = "none", "start"
        try:
            return self.new_mode(("%s INTRO" % name).upper()[:40], spec)
        except MP.ModeProjectError as e:
            compat.messagebox.showinfo("Intro and outro", str(e))
            return None

    @rpc
    def game_set(self, key, value):
        """New value + Set on a row of the game's mode page."""
        if key not in self._stock_rows:
            return ""
        text = self.stage_stock_value(key, value)
        self._publish_game_mode(note=text)
        return text

    @rpc
    def game_stock(self, key):
        """Stock on a row of the game's mode page: the game's own value again."""
        num = self._stock_rows.get(key)
        if num is None or not num.editable:
            return ""
        text = self.stage_stock_value(key, num.value)
        self._publish_game_mode(note=text)
        return text

    # -- the card's read ------------------------------------------------------------------
    @rpc
    def read_cancel(self):
        return self.reading_cancel()

    @rpc
    def read_again(self):
        return self.reading_again()

    def _on_stock_select(self, key):
        num = self._stock_rows.get(key) if key else None
        if num is None:
            self._stock_set(sel=None, note="", value="", row_on=False)
            return
        why = num.why_read_only()
        if why:
            self._stock_set(sel=key, value="", note="Read-only: %s." % why, row_on=False,
                            choices=None)
            return
        row = next((r for r in (self.get("stock") or {}).get("rows", []) if r["key"] == key), None)
        cur = (row["value"] if row else "").replace("●", "").strip()
        choices = None
        note = self._stock_hint(num)
        if num.kind == "path":
            # item 159: which shot this tank position is; the picker lists the shots the
            # switches send alone, and none (the tanks then skip the position)
            choices = (row or {}).get("choices") or []
            cur = (row or {}).get("raw", "")
            note = ("Which shot this tank position is (game program, %s). Pick another shot "
                    "the switches send alone, or none: the tanks then skip this position. "
                    "The counted shots and the spot list follow it." % num.where())
        elif num.kind == "insn":
            note = ("How many spins this spinner needs (game program, %s): the load of the "
                    "game's own count becomes this number, 1 to 255." % num.where())
        self._stock_set(sel=key, value=cur, note=note, row_on=True, choices=choices)

    @rpc
    def stock_refresh(self):
        self.refresh_stock_modes()
        return True

    @rpc
    def stock_select(self, key):
        self._on_stock_select(key)
        return True

    def _settings_staged_fn(self, name):
        """Tk's ``main_window._modes_settings_staged``: the Defaults form adopts an operator
        setting this tab staged (its autostage REPLACES the project's staged settings)."""
        svc = self.window.service("defaults")
        for attr in ("modes_settings_staged", "_modes_settings_staged"):
            fn = getattr(svc, attr, None) if svc is not None else None
            if callable(fn):
                fn(name)
                return True
        return False

    def stage_stock_value(self, row_key, value):
        """Stage *value* for the row; returns the message shown."""
        SM = self._SM()
        num = self._stock_rows.get(row_key)
        build = self._stock_build
        if num is None or build is None:
            return ""
        try:
            got = SM.stage(self.project(), build, num, value)
        except SM.StockModeError as e:
            self._stock_set(note=str(e))
            return str(e)
        label = "%s %s" % (build.mode_name(num.mode_id), self._number_words(build, num).lower())
        if got is None and num.value is None:
            text = "%s is back to the game's own." % label
        elif got is None:
            text = "%s is back to the game's own %s." % (label, SM.display(build, num, num.value))
        else:
            text = "%s: %s -> %s staged for the next Write." % (
                label, SM.display(build, num, num.value), SM.display(build, num, got))
        self._say(text)
        if num.is_adjustment:
            try:
                self._settings_staged_fn(num.adj_name)
            except Exception:                               # noqa: BLE001
                pass
        self.refresh_stock_modes()
        self._stock_set(note=text)
        return text

    @rpc
    def stock_set(self, value=None):
        st = self.get("stock") or {}
        key = st.get("sel")
        if key is None:
            return ""
        return self.stage_stock_value(key, st.get("value", "") if value is None else value)

    @rpc
    def stock_reset(self):
        key = (self.get("stock") or {}).get("sel")
        num = self._stock_rows.get(key) if key else None
        if num is not None and num.editable:
            return self.stage_stock_value(num.row_key, num.value)
        return ""

    @rpc
    def stock_all(self):
        build = self._stock_build
        project = self.project()
        if build is None or not project:
            return 0
        n = self._SM().unstage_all(project, build)
        self._say("the game's own modes: %d change(s) put back to stock" % n)
        for name in build.adjustment_numbers():
            try:
                self._settings_staged_fn(name)
            except Exception:                               # noqa: BLE001
                pass
        self.refresh_stock_modes()
        self._stock_set(note="Every number is back to the game's own (%d change(s) "
                             "undone)." % n)
        return n



_SMALL = ("a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "vs")


def _same_file(a, b):
    """True when paths ``a`` and ``b`` are one file."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _title_case(caption):
    """An operator menu caption (``MULTIBALL BALL SAVE TIME``) in title case, as the tab
    writes names: ``Multiball Ball Save Time``; a word with a digit keeps its capitals."""
    out = []
    for i, w in enumerate(str(caption).split()):
        low = w.lower()
        if any(c.isdigit() for c in w):
            out.append(w)
        elif i and low in _SMALL:
            out.append(low)
        else:
            out.append(low[:1].upper() + low[1:])
    return " ".join(out)


def _where_words(num):
    """Where a number lives, as a person reads it (the tooltip has the setting's name or the
    address): an operator setting with its range, or built into the game."""
    if num.kind == "adj" or num.is_adjustment:
        rng = num.adj_range
        return ("Operator setting, %d to %d (also on the Defaults tab)" % rng if rng
                else "Operator setting (also on the Defaults tab)")
    if num.shared and num.editable:
        return "Built into the game, shared by %d modes" % num.shared
    return "Built into the game"


def _why_words(num):
    """Why a number cannot be changed here, in plain words ("" when it can); the exact reason
    is in the row's tooltip."""
    if num.editable:
        return ""
    if num.klass == "code" or num.kind == "code":
        return "The game works this out as it plays, so it cannot be changed here."
    if num.is_adjustment and num.range_inverted:
        return num.why_read_only()[:1].upper() + num.why_read_only()[1:] + "."
    if num.klass == "uncertain":
        return ("The app can't be sure what the game does with this number, so it is not "
                "changed here.")
    if num.klass == "scene":
        return "It lives in a scene file, not in the game program."
    if num.value is None:
        return "Its value hasn't been read, so it is not changed here."
    return "The app can't change this number in place safely, so it is not changed here."


TAB = ModesTab


