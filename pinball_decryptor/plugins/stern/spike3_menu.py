"""Our operator-menu rows on a Spike 3 card (PAD-1325): the game program grown so its menu lists them.

A Spike 2 Write puts EDITION (and MUSIC MODE, the picture rows, CO-OP PLAY, HANDICAP) in the game's
operator menu with same-size writes and an appended category table in the program it rewrites
(engine's text step). A Spike 3 game program is a 64-bit PIE on the encrypted games partition: the
Spike 3 Write reads it off the card's games volume, takes over the setting the game no longer uses
(:func:`.menu_settings.plan_many`), grows the menu's category table so a page lists the row
(:func:`.menu_settings.grow_wide_program`, PAD-1321), reads the result back
(:func:`.menu_settings.check`) and puts the program on the card whole, as it does the scenes it
rewrites (``ext4_grow`` through the volume's encryption; its SD-validation record refreshed with the
rest).

Today the rows are EDITION (:mod:`.editions`): the number a Spike 3 multi-boot card of the game's
editions (tools/spike3_emu/mks3multi.py ``--editions``) boots by at the next power-up. The plan
takes a list, so the other menu rows join it as their 64-bit runtimes land.
"""
from __future__ import annotations

import os

from . import menu_settings as MS


class MenuPlan:
    """The grown game program for a Spike 3 card: ``rel`` (its path on the games volume),
    ``staged`` (the file to put there whole), ``settings`` (the :class:`.menu_settings.MenuSetting`
    of each row it lists)."""

    def __init__(self, rel, staged, settings):
        self.rel, self.staged, self.settings = rel, staged, list(settings)

    @property
    def job(self):
        return (self.rel, self.staged)

    def live(self, key):
        """PAD-1326: the live value's address (the program's own) of row *key*, or 0 when it is not on."""
        return next((s.live for s in self.settings if s.key == key), 0)


def coop_row_asked(project):
    """PAD-1326: whether this Spike 3 build's co-op play asks for CO-OP PLAY in the operator menu (co-op goes on
    and the project switches it there: coop_play.menu_asked)."""
    from . import coop_play as CP
    from . import spike3_modes
    return CP.menu_asked(project) and spike3_modes.coop_wanted(project) is not None


def hand_row_asked(project):
    """PAD-1326: whether this Spike 3 build's handicaps ask for HANDICAP in the operator menu (always, as on Spike 2:
    with no setting left for it the handicaps are always on)."""
    from . import handicap as HC, spike3_modes
    return HC.load(project) and spike3_modes.hand_wanted(project) is not None


def diff_row_asked(project):
    """PAD-2061: whether this Spike 3 build asks for GAME DIFFICULTY (the presets for every player) in the operator
    menu: with no row the presets stay off the card."""
    from . import handicap as HC, spike3_modes
    return HC.load_difficulty(project) and spike3_modes.hand_wanted(project) is not None


def _diff_row():
    from . import handicap as HC
    return (MS.DIFFICULTY, HC.DIFF_VALUES, (), {"default": HC.DIFF_DEFAULT, "help_text": HC.DIFF_HELP,
                                                "from_zero": True})


def _hand_row():
    from . import handicap as HC
    return (MS.HANDICAP, HC.MENU_VALUES, (), {"default": 1, "help_text": HC.MENU_HELP, "onoff": True})


def access_rows(project):
    """PAD-1607: the COLOR BLIND, SPOKEN SCORES and CAPTIONS (PAD-2399) rows this Spike 3 build's accessibility options ask for
    (:func:`.spike3_modes.access_wanted`), as Spike 2's (engine ``_ColourBlindMenu`` / ``_SpokenScoresMenu`` /
    ``_CaptionsMenu``). No CAPTIONS row without words to show, as there."""
    from . import accessibility as AC
    from . import captions as CAP
    from . import spike3_modes
    acc = spike3_modes.access_wanted(project)
    if acc is None:
        return []
    rows = []
    if acc[0].get("cvd"):
        rows.append((MS.COLOUR_BLIND, AC.CVD_MENU_VALUES, (), {"default": AC.preset_value(acc[0]["cvd"]) + 1,
                                                               "help_text": AC.CVD_MENU_HELP, "from_zero": True}))
    if acc[0].get("spoken"):
        rows.append((MS.SPOKEN_SCORES, 2, (), {"default": 1, "help_text": AC.SPOKEN_MENU_HELP, "onoff": True}))
    if acc[0].get("captions") and not CAP.refusal(project, keys=False):
        rows.append((MS.CAPTIONS, 2, (), {"default": 1, "help_text": AC.CAPTIONS_MENU_HELP, "onoff": True}))
        # PAD-2410: how they look, as engine ``_CaptionLookMenu``: each starts on the project's choice and gives way
        for look, value in AC.caption_look(project).items():
            spec = AC.CAPTION_LOOK[look]
            rows.append((spec["key"], len(spec["choices"]), (), {"default": value + 1, "help_text": spec["help"],
                                                                 "from_zero": True, "yields": True}))
    return rows


def look_live(live):
    """PAD-2410: ``{look: where its row keeps its value}`` of the caption look rows placed; *live* is a row key's."""
    from . import accessibility as AC
    return {look: live(spec["key"]) for look, spec in AC.CAPTION_LOOK.items() if live(spec["key"])}


def looks_left(keys, log):
    """PAD-2410: say once which of *keys* are caption look rows with no room in the menu."""
    said = [MS.SETTINGS[k][1] for k in MS.CAPTION_LOOKS if k in keys]
    if said:
        log("Captions: no room in this game's operator menu for %s, so the captions keep what the Play options tab "
            "has for %s." % (", ".join(said), "it" if len(said) == 1 else "them"), "info")


def saved_row_asked(project):
    """PAD-1402: whether one of the project's modes keeps saved progress, so SAVED PROGRESS goes in the operator menu."""
    from . import saved_progress as SP
    return SP.project_wants(project)


def _saved_row():
    from . import saved_progress as SP
    return (MS.SAVED_PROGRESS, len(SP.MENU_NAMES), SP.MENU_NAMES, {"default": SP.MENU_DEFAULT})


def image_row_asked(project):
    """PAD-2144: the project's image set names when IMAGE SET goes in this Spike 3 build's operator menu (ticked on the
    Service menu tab, and a theme has scene files of its own, as on Spike 2), else ``[]``. With THEMES unticked, any
    theme's pictures bring it: a project from before PAD-2377 picks them with it alone. The Write's other gates (a card
    image, a host that can add files, a known title) are the engine's (``_scenes_for_build``)."""
    from . import scene_variants as SV
    from . import service_menu as SvM
    sets = SV.load(project)
    off = SvM.off_keys(project)
    if not sets or "image_set" in off:
        return []
    if not SV.scene_files(sets) and not ("themes" in off and any(sets.get(k) for k in ("scenes", "images", "colour"))):
        return []
    return list(sets["names"])


def themes_row_asked(project):
    """PAD-2377: the project's theme names when THEMES goes in this Spike 3 build's operator menu (the project has
    themes and THEMES is ticked on the Service menu tab), else ``[]``: :func:`image_row_asked`'s gates."""
    from . import scene_variants as SV
    from . import service_menu as SvM
    sets = SV.load(project)
    if not sets or "themes" in SvM.off_keys(project):
        return []
    return list(sets["names"])


def _themes_row(names):
    return (MS.THEMES, len(names), tuple(names), {"default": 1})


def _image_row(names):
    return (MS.IMAGE_SET, len(names), tuple(names), {"default": 1})
def online_row_asked(project):
    """PAD-2142: whether this Spike 3 build asks for ONLINE CO-OP in the operator menu: ticked on the Service menu
    tab, online co-op set up (Network tab) and the card's score feed posting to the campaign's server, as Spike 2's
    (engine ``_OnlineCoopMenu``)."""
    from . import online_coop as OC, service_menu as SvM, spike3_modes
    if SvM.ONLINE_KEY not in SvM.on_keys(project):
        return False
    oc = OC.wanted(project)
    if not oc:
        return False
    url = spike3_modes.feed_wanted(project)[0]
    return bool(url) and url.strip() == oc["url"].strip()


def _online_row():
    from . import online_coop as OC
    return (MS.ONLINE_COOP, 2, (), {"default": 2, "help_text": OC.MENU_HELP, "onoff": True})


def _coop_row():
    from . import coop_play as CP
    return (MS.COOP_PLAY, CP.MENU_VALUES_A64, (), {"default": 1, "help_text": CP.MENU_HELP_A64, "from_zero": True})


def editions_wanted(project, log):
    """The project's edition names when they go on a Spike 3 card, else ``[]`` (said why)."""
    from . import editions as Ed
    names = Ed.load(project)
    if not Ed.count(names):
        return []
    why = Ed.project_refusal(project)
    if why:
        log("Editions: EDITION is not added to this card: %s" % why, "warning")
        return []
    log("Editions: this card is one of %d editions (%s)." % (
        len(names), ", ".join("%d %s" % (i + 1, n) for i, n in enumerate(names))), "info")
    return names


def history_row_asked(project):
    """PAD-2141: whether the Service menu tab ticks GAME HISTORY (pad-rec.so records each game on Spike 3 too)."""
    from . import service_menu as SvM
    return SvM.HISTORY_KEY in SvM.on_keys(project)


def _history_row():
    from . import game_history as GH
    return (MS.GAME_HISTORY, GH.MENU_VALUES, GH.MENU_NAMES, {"default": GH.MENU_DEFAULT, "help_text": GH.MENU_HELP})


def quiet_rows(project, raw=None):
    """PAD-2415: QUIET HOURS when the Service menu tab ticks it; with the game program *raw*, only where the game's
    clock, volume and knocker can be found in it (:func:`quiet_refusal` says why not)."""
    from . import quiet_hours as QH, service_menu as SvM
    if SvM.QUIET_KEY not in SvM.on_keys(project) or raw is not None and quiet_refusal(raw):
        return []
    return [(MS.QUIET_HOURS, QH.MENU_VALUES, (), {"default": QH.MENU_DEFAULT, "help_text": QH.MENU_HELP,
                                                  "onoff": True})]          # stored 0 / 1, as the runtime reads it


def quiet_refusal(raw):
    """Why quiet hours cannot run on the game program *raw*, "" when they can."""
    from . import quiet_hours as QH
    try:
        QH.facts_wide(raw)
    except ValueError as e:
        return str(e)
    return ""


def play_rows(project, raw=None):
    """PAD-2470: PLAY TIMES when the Service menu tab ticks it; with the game program *raw*, only where the game's clock
    and buttons can be found in it (:func:`.play_times.refusal` says why not)."""
    from . import play_times as PT, service_menu as SvM
    if SvM.PLAY_KEY not in SvM.on_keys(project) or raw is not None and PT.refusal(raw):
        return []
    return [(MS.PLAY_TIMES, PT.MENU_VALUES, (), {"default": PT.MENU_DEFAULT, "help_text": PT.MENU_HELP,
                                                 "onoff": True})]           # stored 0 / 1, as the runtime reads it


def race_refusal(project, raw):
    """PAD-2531: why RACE YOUR BEST cannot run on the game program *raw* of *project*'s card, "" when it can."""
    from . import race_best as RB, score_feed as SF
    return RB.refusal(raw, SF.project_title(project, probe=True))


def race_rows(project, raw=None):
    """PAD-2531: RACE YOUR BEST when the Service menu tab ticks it; with the game program *raw*, only where the game's
    scores and ball in play can be found in it (:func:`race_refusal` says why not)."""
    from . import race_best as RB, service_menu as SvM
    if SvM.RACE_KEY not in SvM.on_keys(project) or raw is not None and race_refusal(project, raw):
        return []
    return [(MS.RACE_BEST, RB.MENU_VALUES, (), {"default": RB.MENU_DEFAULT, "help_text": RB.MENU_HELP,
                                                "onoff": True})]            # stored 0 / 1, as the runtime reads it


def quiet_no_port(project):
    """Why nothing on *project*'s card would act on the QUIET HOURS or PLAY TIMES row, "" when the runtime goes on it: the plan needs
    the build's port, and without one the row would sit in the menu doing nothing."""
    from .clip_variants import project_title
    if project_title(project, probe=True) is None:
        return "the app does not know this game version well enough to run it yet"
    return ""


def video_row_asked(project):
    """PAD-2141: whether the project has a video mode, so VIDEO MODES goes in the operator menu (as on Spike 2: the
    runtime reads the row through videomodes.cfg once the mode is on the card)."""
    from . import video_modes_setting as VMS
    return VMS.project_wants(project)


def _video_row():
    from . import video_modes_setting as VMS
    return (MS.VIDEO_MODES, VMS.MENU_VALUES, (), {"default": VMS.MENU_DEFAULT, "help_text": VMS.MENU_HELP,
                                                  "from_zero": True})


def coop_more_rows(project):
    """PAD-2141: the co-op rows the Service menu tab ticks each on its own (MODES AVAILABLE, DEFAULT STYLE, STYLE
    SELECTION, CO-OP AWARDS, CHARACTER PICK TIME), when co-op play goes on this Spike 3 build. coop.cfg names their
    live values, as on Spike 2 (coop_play.rows_text, extra_lines)."""
    from . import coop_play as CP
    from . import spike3_modes
    if not CP.load(project) or spike3_modes.coop_wanted(project) is None:
        return []
    rows = [(k, n, (), {"default": d, "help_text": h, "from_zero": True}) for k, n, h, d in CP.alt_rows(project)]
    rows += [(k, n, (), dict(o, default=d, help_text=h)) for k, n, h, d, o in CP.extra_rows(project)]
    return rows


def comp_rows(project):
    """PAD-2141: PROLONGED COMPETITION, ticked on the Service menu tab, when Prolonged Competition goes on this build
    (comp.cfg ``setting`` names its live value)."""
    from . import prolonged_comp as PCo
    from . import service_menu as SvM
    from . import spike3_modes
    if PCo.ROW_KEY not in SvM.on_keys(project) or spike3_modes.comp_wanted(project) is None:
        return []
    return [(PCo.ROW_KEY, 2, (), {"default": 2, "help_text": PCo.ROW_HELP, "onoff": True})]


def practice_refusal(project, raw):
    """PAD-2141: why PRACTICE MODE cannot go on the Spike 3 game program *raw* (bytes), or "". It starts the game's own
    modes through the card's port, so the port must list them."""
    from . import game_mode_start as GMS
    from . import mode_write as MW
    from .clip_variants import project_title
    prof = project_title(project, probe=True)
    if prof is None:
        return "the app cannot tell which game this project is for"
    try:
        port = MW.find_port(prof, raw)
        with open(port, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except (MW.ModeWriteError, OSError) as e:
        return str(e)
    if not GMS.modes(text):
        return "PAD cannot start this game's modes on Spike 3 yet"
    return ""


def practice_rows(project, raw=None):
    """PAD-2141: PRACTICE MODE, with PRACTICE BALL SAVE and PRACTICE AUTO QUIT beside it, as the Service menu tab ticks
    them (the engine's _ModeSelectMenu, _PracticeSaveMenu and _PracticeIdleMenu rows). With the game program *raw*,
    none when :func:`practice_refusal` says the card cannot run it."""
    from . import mode_select as MSel
    from . import service_menu as SvM
    on = SvM.on_keys(project)
    if SvM.MSEL_KEY not in on or (raw is not None and practice_refusal(project, raw)):
        return []
    rows = [(MSel.KEY, 2, (), {"default": MSel.MENU_DEFAULT, "help_text": MSel.MENU_HELP, "onoff": True})]
    if SvM.PSAVE_KEY in on:
        names = MSel.save_names(SvM.most_of(project, SvM.PSAVE_KEY))
        rows.append((MSel.SAVE_KEY, len(names), names, {"default": MSel.SAVE_DEFAULT, "help_text": MSel.SAVE_HELP,
                                                         "from_zero": True}))
    if SvM.PIDLE_KEY in on:
        n = MSel.idle_values(SvM.most_of(project, SvM.PIDLE_KEY))
        rows.append((MSel.IDLE_KEY, n, (), {"default": min(MSel.IDLE_DEFAULT, n), "help_text": MSel.IDLE_HELP,
                                            "from_zero": True}))
    return rows


def _port_text(project, raw):
    """The text of the port of the card *project* came from, for its game program *raw*; "" when it has none."""
    from . import mode_write as MW
    from .clip_variants import project_title
    prof = project_title(project, probe=True)
    if prof is None:
        return ""
    try:
        with open(MW.find_port(prof, raw), encoding="utf-8", errors="replace") as f:
            return f.read()
    except (MW.ModeWriteError, OSError):
        return ""


def start_rows(project, raw=None):
    """PAD-2371: CUSTOM START MENUS and MENU COUNTDOWN, as the Service menu tab ticks them (the engine's
    _StartMenuRowMenu rows). With the game program *raw*, only the ones its port can act on."""
    from . import service_menu as SvM
    from . import start_menu as SMn
    keys = [k for k in SMn.ROW_KEYS if k in SvM.on_keys(project)]
    if keys and raw is not None:
        can = SMn.port_can(_port_text(project, raw))
        keys = [k for k in keys if can["countdown" if k == SMn.COUNT_KEY else "menu"]]
    if SMn.MENUS_KEY in keys and not SMn.load(project)["menus"]:
        keys.remove(SMn.MENUS_KEY)                      # off for the whole card: the row would switch nothing
    rows = []
    for k in keys:
        if k == SMn.MENUS_KEY:
            rows.append((k, 2, (), {"onoff": True, "default": 2, "help_text": SMn.MENUS_HELP}))
        else:
            rows.append((k, SMn.COUNT_VALUES, (), {"from_zero": True, "low": SMn.COUNT_MIN,
                                                   "default": SMn.count_row_default(project),
                                                   "help_text": SMn.COUNT_HELP}))
    return rows


def more_rows(project, raw=None):
    """PAD-2141: the Spike-2 rows a Spike 3 card now carries too, in the engine's order."""
    return (coop_more_rows(project) + comp_rows(project)
            + ([_video_row()] if video_row_asked(project) else [])
            + ([_history_row()] if history_row_asked(project) else [])
            + quiet_rows(project, raw)
            + play_rows(project, raw)
            + race_rows(project, raw)
            + practice_rows(project, raw)
            + start_rows(project, raw)
            + battle_rows(project)
            + boot_rows(project))


def battle_rows(project):
    """PAD-2251: the Split Flipper Battle's rows (BATTLE AUTO QUIT, then SPLIT FLIPPER BATTLE, BATTLE ROUNDS and the
    rest the project's battle has), when the battle goes on the card, as the engine's _BattleIdleMenu and
    _BattleRowMenu put them on a Spike 2 card. Each keeps its value in its own cfg file for the battle."""
    from . import battle_build as BB
    from . import split_battle as SB
    if not BB.row_wanted(project):
        return []
    secs = SB.idle_clean(SB.idle_of(project))
    rows = [(SB.IDLE_KEY, SB.IDLE_VALUES, (), {"default": secs // SB.IDLE_STEP + 1, "help_text": SB.IDLE_HELP,
                                                "from_zero": True})]
    for k in SB.row_keys_of(project):
        _cap, _label, _cfg, n, default, opts, help_text, _where = SB.ROWS[k]
        rows.append((k, n, (), dict(opts, default=default, help_text=help_text)))
    return rows


def battle_live(menu):
    """PAD-2251: ``{row key: where it keeps its value}`` of the battle's rows the grow placed (none: no row)."""
    from . import split_battle as SB
    if menu is None:
        return {}
    return {k: menu.live(k) for k in (SB.IDLE_KEY,) + SB.ROW_KEYS if menu.live(k)}


def owner_defaults(project, rows):
    """PAD-2141: *rows* with the values the owner picked on the Service menu tab as their defaults, as a Spike 2 card
    has them (service_menu.arrange): a value the row no longer offers is left out, a lowered top caps it."""
    from . import service_menu as SvM
    try:
        values = SvM.load(project).get("values") or {}
    except Exception:                                   # noqa: BLE001 - no tab file: the rows' own defaults
        values = {}
    out = []
    for row in rows:
        if row[0] in values:
            try:
                d = min(int(values[row[0]]), int(row[1]))
            except (TypeError, ValueError):
                d = 0
            if d >= 1:
                row = tuple(row[:3]) + (dict(row[3] if len(row) > 3 else {}, default=d),)
        out.append(row)
    return out


def boot_rows(project):
    """PAD-2141: BOOT MENU and BOOT MENU TIMER, as the Service menu tab ticks them (the engine's _BootShowMenu /
    _BootTimerMenu rows). padmenu.so keeps a multi-boot card's one value from them, on Spike 3 as on Spike 2."""
    from . import boot_flip as BF
    from . import service_menu as SvM
    on = SvM.on_keys(project)
    rows = []
    if SvM.SHOW_KEY in on:
        rows.append((SvM.SHOW_KEY, 2, (), {"default": BF.SHOW_DEFAULT, "help_text": BF.SHOW_HELP, "onoff": True}))
    if SvM.TIMER_KEY in on:
        rows.append((SvM.TIMER_KEY, BF.TIMER_VALUES, (), {"default": BF.TIMER_DEFAULT, "help_text": BF.TIMER_HELP,
                                                          "from_zero": True}))
    return rows


def boot_cfg_text(settings):
    """PAD-2141: ``padmenu.cfg``'s BOOT MENU / BOOT MENU TIMER lines for the placed *settings* (``""``: neither went
    on). A row of the game's own is named by its address in the program file: padmenu.so adds the game's load base."""
    from . import boot_flip as BF
    from . import service_menu as SvM
    by_key = {st.key: st for st in settings}
    show, timer = by_key.get(SvM.SHOW_KEY), by_key.get(SvM.TIMER_KEY)
    return BF.card_lines((show.live, show.key, show.default) if show is not None and show.live else None,
                         (timer.live, timer.key, timer.default) if timer is not None and timer.live else None)


def rows_wanted(project, raw=None):
    """The project's rows this module puts on a Spike 3 card (``[(key, values, names)]``, for
    :func:`grow`), quietly: :func:`plan` says why one is left out. PAD-1324's music modes grow their
    own copy of the program (``game.pad``, which the modes' hook runs in the card's program's place)
    with these beside MUSIC MODE, so the program the machine runs carries EDITION either way."""
    from . import editions as Ed
    from . import service_menu as SvM
    names = Ed.load(project)
    rows = ([] if not Ed.count(names) or Ed.project_refusal(project) or "edition" in SvM.off_keys(project)
            else [(MS.EDITION, len(names), names)])          # PAD-1393 round 2: EDITION unticked on the tab
    if coop_row_asked(project):                         # PAD-1326: the CO-OP PLAY and HANDICAP rows too
        rows.append(_coop_row())
    if diff_row_asked(project):                         # PAD-2061
        rows.append(_diff_row())
    if hand_row_asked(project):
        rows.append(_hand_row())
    if saved_row_asked(project):                        # PAD-1402
        rows.append(_saved_row())
    rows += access_rows(project)                        # PAD-1607
    rows += more_rows(project, raw)                     # PAD-2141 (*raw*: the game program, for PRACTICE MODE)
    names = themes_row_asked(project)                   # PAD-2377
    if names:
        rows.append(_themes_row(names))
    names = image_row_asked(project)                    # PAD-2144
    if names:
        rows.append(_image_row(names))
    if online_row_asked(project):                       # PAD-2142
        rows.append(_online_row())
    return owner_defaults(project, rows)


def grow(raw, wanted):
    """``(grown program bytes, [MenuSetting], {key: reason})`` for the 64-bit program *raw* with
    *wanted* (``[(key, values, names), ...]``, :func:`.menu_settings.plan_many`'s) in its menu.
    The settings it cannot take are in the reasons; the bytes are *raw* unchanged when none go.
    Every setting placed is read back from the grown bytes (:func:`.menu_settings.check`)."""
    from .adjustments import AdjustmentTable
    t = AdjustmentTable(bytes(raw), wide_ok=True)
    if not t.wide:
        raise MS.MenuSettingError("this is not a Spike 3 (64-bit) game program")
    settings, writes, cat, refused = MS.plan_many(t, wanted)
    if not settings:
        return bytes(raw), [], refused
    buf = bytearray(raw)
    for off, b in writes.items():
        buf[off:off + len(b)] = b
    out = bytes(buf)
    if cat is not None:
        out = MS.grow_wide_program(AdjustmentTable(out, wide_ok=True), cat, *settings)
    for s in settings:
        if MS.is_shared(s):                     # PAD-2141: its row is MORE SETTINGS' value row, the runtime's
            continue
        bad = MS.check(out, s)
        if bad:
            raise MS.MenuSettingError("%s did not read back from the grown program (%s)"
                                      % (MS.SETTINGS[s.key][1], "; ".join(bad)))
    return out, settings, refused


#: PAD-1326: each row's own words when it cannot go on, and once it is on
_LEFT = {
    MS.EDITION: ("Editions: EDITION could not be added to the operator menu (%s), so a Multi-boot "
                 "card cannot pick this card by it."),
    MS.COOP_PLAY: ("Co-op play: CO-OP PLAY could not be added to the operator menu (%s), so co-op play "
                   "is left out of this card."),
    MS.HANDICAP: ("Handicaps: HANDICAP could not be added to the operator menu (%s), so the handicaps are "
                  "always on on this card."),
    MS.DIFFICULTY: ("Game difficulty: GAME DIFFICULTY could not be added to the operator menu (%s), so the game "
                    "plays at its own settings on this card."),                    # PAD-2061
    MS.COLOUR_BLIND: ("Color-blind inserts: COLOR BLIND could not be added to the operator menu (%s), so the "
                      "color-blind colors are always on on this card."),             # PAD-1607, as on Spike 2
    MS.SPOKEN_SCORES: ("Spoken scores: SPOKEN SCORES could not be added to the operator menu (%s), so this card "
                       "says no scores."),
    MS.CAPTIONS: ("Captions: CAPTIONS could not be added to the operator menu (%s), so this card shows no "
                  "captions."),                                                    # PAD-2399
    MS.IMAGE_SET: ("Image sets: IMAGE SET could not be added to the operator menu (%s), so a theme's pictures cannot "
                   "be picked on their own on this card."),                        # PAD-2144
    MS.THEMES: "Themes: THEMES could not be added to the operator menu (%s).",      # PAD-2377, as on Spike 2
    MS.SAVED_PROGRESS: ("Saved progress: SAVED PROGRESS could not be added to the operator menu (%s), so this card "
                        "saves no progress between games."),                         # PAD-2142
    MS.ONLINE_COOP: ("Online co-op: ONLINE CO-OP could not be added to the operator menu (%s). Online co-op stays "
                     "on, with no switch for it."),                                 # PAD-2142
    # PAD-2141
    MS.ALT_AVAIL: ("Co-op play: MODES AVAILABLE could not be added to the operator menu (%s), so the start menu "
                   "offers the co-op games the project picked."),
    MS.ALT_STYLE: ("Co-op play: DEFAULT STYLE could not be added to the operator menu (%s), so co-op games start in "
                   "the project's default style."),
    MS.ALT_PICK: ("Co-op play: STYLE SELECTION could not be added to the operator menu (%s), so players pick the style "
                  "as the project set it."),
    MS.COOP_AWARDS: ("Co-op play: CO-OP AWARDS could not be added to the operator menu (%s), so co-op games always "
                     "end with the awards."),
    MS.COOP_PICK_TIME: ("Co-op play: CHARACTER PICK TIME could not be added to the operator menu (%s), so players "
                        "get the project's pick time."),
    MS.PROLONGED_COMP: ("Prolonged Competition: PROLONGED COMPETITION could not be added to the operator menu (%s), "
                        "so it is always on the start menu."),
    MS.VIDEO_MODES: ("Video modes: VIDEO MODES could not be added to the operator menu (%s), so the video modes "
                     "always play as made (Normal)."),
    MS.GAME_HISTORY: ("Game history: GAME HISTORY could not be added to the operator menu (%s). The machine records "
                      "its games; Machine care turns that off."),
    MS.QUIET_HOURS: ("Quiet hours: QUIET HOURS could not be added to the operator menu (%s), so this card has no quiet "
                     "hours."),                                                     # PAD-2415
    MS.PLAY_TIMES: ("Play times: PLAY TIMES could not be added to the operator menu (%s), so this card has no play "
                    "times."),                                                      # PAD-2470
    MS.RACE_BEST: ("Race your best: RACE YOUR BEST could not be added to the operator menu (%s), so this card does not "
                   "compare games with the best one."),                             # PAD-2531
    MS.MODE_SELECT: ("Practice mode: PRACTICE MODE could not be added to the operator menu (%s), so the card has no "
                     "practice mode."),
    MS.PRACTICE_SAVE: ("Practice mode: PRACTICE BALL SAVE could not be added to the operator menu (%s), so practice "
                       "balls get the game's own ball save only."),
    MS.PRACTICE_IDLE: ("Practice mode: PRACTICE AUTO QUIT could not be added to the operator menu (%s), so a practice "
                       "game never quits on its own."),
    MS.CUSTOM_MENUS: ("Start menu: CUSTOM START MENUS could not be added to the operator menu (%s), so the operator "
                      "cannot switch the start menu back to the game's own."),       # PAD-2371
    MS.MENU_COUNTDOWN: ("Start menu: MENU COUNTDOWN could not be added to the operator menu (%s), so the operator "
                        "cannot change the countdown there."),
    MS.BOOT_SHOW: ("Boot menu: BOOT MENU could not be added to the operator menu (%s), so this game cannot change the "
                   "boot menu. The Multi-boot tab's choice, or another game's row, decides."),
    MS.BOOT_TIMER: ("Boot menu timer: BOOT MENU TIMER could not be added to the operator menu (%s), so this game "
                    "cannot change the boot menu's countdown."),
}
#: PAD-1326: a row whose absence is no warning (the part goes on without it)
_QUIET = (MS.HANDICAP, MS.COLOUR_BLIND)

#: PAD-2141: what each newer row does, once it is on (the Spike 2 engine's own words)
_DOES = {
    MS.SAVED_PROGRESS: "set it to Clear to delete what the modes saved. A factory reset clears it too.",
    MS.ALT_AVAIL: "it picks which co-op games the start menu offers.",
    MS.ALT_STYLE: "it picks the style a co-op game starts in.",
    MS.ALT_PICK: "it says whether players pick the co-op style.",
    MS.COOP_AWARDS: "On by default. Off: co-op games end without the awards.",
    MS.COOP_PICK_TIME: "the seconds players get to pick a character. 0: no limit.",
    MS.PROLONGED_COMP: "On by default. Off: the start menu has no Prolonged Competition.",
    MS.VIDEO_MODES: "Normal by default. 0 turns the video modes off.",
    MS.GAME_HISTORY: "On by default. Off: the machine records no more games. Clear: it deletes the games it holds and "
                     "stops recording.",
    MS.QUIET_HOURS: "Off by default. On: the machine turns itself down between the two times you picked, with the "
                    "knocker and shaker off.",
    MS.PLAY_TIMES: "Off by default. On: a game outside the play times you picked needs the PIN.",
    MS.RACE_BEST: "Off by default. On: the screen shows how far ahead of or behind the machine's best game you are.",
    MS.MODE_SELECT: "On by default. On: the start menu can begin any of the game's modes, and a practice game sends "
                    "nothing to Insider Connected. Off: the start menu has no Practice entry.",
    MS.PRACTICE_SAVE: "Off by default. It adds seconds to the ball save of each practice ball.",
    MS.PRACTICE_IDLE: ("when nobody presses a flipper for that many seconds, a practice game goes back to the "
                       "start menu. 15 seconds by default. 0 turns it off."),
    MS.CUSTOM_MENUS: "On by default. Off: the game's own start menu, as Stern made it.",        # PAD-2371
    MS.MENU_COUNTDOWN: "the seconds the start menu waits before it closes, 10 to 60.",
    MS.BOOT_SHOW: "on a multi-boot card, On shows the boot menu at power-up. Off starts the last game played. One "
                  "setting for the whole card.",
    MS.BOOT_TIMER: "the seconds the boot menu counts down before it starts the highlighted game. 0: it waits for "
                   "SELECT. One setting for the whole card.",
}


def _placed(s, names, log):
    if s.key == MS.EDITION:
        log("Editions: EDITION is in the operator menu (%s), values 1 to %d, its help line \"%s\". "
            "Put this card on a Multi-boot card with the other editions, in that order, and the "
            "setting picks the one that boots." % (s.where, s.values, s.help), "info")
    elif s.key == MS.COOP_PLAY:
        log("Co-op play: CO-OP PLAY is in the operator menu (%s), 0 (Off) by default. At 1 (On) the start "
            "menu offers CO-OP PLAY and the TEAM PLAY games (hold both flipper buttons in attract to open it), "
            "and holding the right flipper button while pressing Start adds a teammate. Co-op and "
            "team games stay off Insider Connected. Every other game is sent as usual." % s.where, "info")
    elif s.key == MS.HANDICAP:
        log("Handicaps: HANDICAP is in the operator menu (%s), Off by default. On: each player picks a handicap at "
            "their first ball." % s.where, "info")
    elif s.key == MS.DIFFICULTY:                        # PAD-2061
        log("Game difficulty: GAME DIFFICULTY is in the operator menu (%s). Medium by default, which is the game's "
            "own settings." % s.where, "info")
    elif s.key == MS.COLOUR_BLIND:                      # PAD-1607
        log("Color-blind inserts: COLOR BLIND is in the operator menu (%s): 0 Off, 1 red-green, 2 blue-yellow."
            % s.where, "info")
    elif s.key == MS.SPOKEN_SCORES:
        log("Spoken scores: SPOKEN SCORES is in the operator menu (%s), Off by default. On: the machine says each "
            "player's score at the end of each ball." % s.where, "info")
    elif s.key == MS.CAPTIONS:                          # PAD-2399
        log("Captions: CAPTIONS is in the operator menu (%s), Off by default. Set it to On and each callout's words "
            "show on the screen while it plays." % s.where, "info")
    elif s.key in MS.CAPTION_LOOKS:                     # PAD-2410
        log("Captions: %s is in the operator menu (%s)." % (MS.SETTINGS[s.key][1], s.where), "info")
    elif s.key == MS.IMAGE_SET:                         # PAD-2144
        log("Image sets: IMAGE SET is in the operator menu (%s). It picks which theme's pictures the screens show, "
            "1 to %d, 1 by default. A change shows from the next start of the game." % (s.where, s.values), "info")
    elif s.key == MS.THEMES:                            # PAD-2377
        log("Themes: THEMES is in the operator menu (%s). It picks the whole theme, 1 to %d, 1 by default. The music "
            "changes at once. The pictures and clips change from the next start of the game." % (s.where, s.values),
            "info")
    elif s.key == MS.SAVED_PROGRESS:                    # PAD-2142
        log("Saved progress: SAVED PROGRESS is in the operator menu (%s)." % s.where, "info")
    elif s.key == MS.ONLINE_COOP:                       # PAD-2142
        log("Online co-op: ONLINE CO-OP is in the operator menu (%s), On by default. Off: this machine sends no "
            "online co-op counts. Its scores still go." % s.where, "info")
    elif s.key in _DOES:                                # PAD-2141
        lead = _LEFT[s.key].split(":", 1)[0]
        log("%s: %s is in the operator menu (%s): %s" % (lead, MS.SETTINGS[s.key][1], s.where, _DOES[s.key]), "info")


def plan(project, reader, work, log=None, image_names=(), theme_names=()):
    """The grown game program for the Spike 3 games volume *reader* (an Ext4Reader over it), or
    None when the project asks for no row this card can take (each reason in the log, as a Spike 2
    Write leaves EDITION out: the rest of the project is still written). PAD-1326: CO-OP PLAY too,
    when co-op goes on and the project switches it in the menu (its live value goes in coop.cfg:
    :meth:`MenuPlan.live`). PAD-2144: IMAGE SET too, with *image_names* (the image sets the engine built for this
    card: :func:`.engine.spike3_scene_sets`). PAD-2377: and THEMES, with *theme_names*."""
    from . import spike3_modes
    log = log or (lambda *a, **k: None)
    from . import service_menu as SvM
    names = editions_wanted(project, log) if "edition" not in SvM.off_keys(project) else []
    # PAD-2141 / PAD-2142: every row rows_wanted lists (GAME DIFFICULTY and SAVED PROGRESS were left out here, so a
    # card without music modes got neither), EDITION when editions_wanted said it goes
    wanted = ([r for r in rows_wanted(project) if r[0] not in (MS.THEMES, MS.IMAGE_SET)
               and (r[0] != MS.EDITION or names)]
              + ([_themes_row(theme_names)] if theme_names else [])   # PAD-2377
              + ([_image_row(image_names)] if image_names else []))   # PAD-2144: the sets the engine built
    if not wanted:
        return None

    def left(why, keys=None):
        for key in keys or [w[0] for w in wanted]:
            if key in MS.CAPTION_LOOKS:                 # PAD-2410: looks_left says these once, CAPTIONS' line does here
                continue
            log(_LEFT[key] % str(why).rstrip("."), "info" if key in _QUIET else "warning")
        return None
    try:
        state, target = spike3_modes.card_state(reader)
    except Exception as e:                              # noqa: BLE001 - an unreadable link
        return left("the card's /games/game could not be read: %s" % e)
    if state == "multiboot":
        return left("this is a multi-boot card; each game's own card takes it, and the "
                    "Multi-boot tab puts those cards together")
    if state not in ("stock", "modes") or not target:
        return left("the card's /games/game names no game program")
    node = spike3_modes.game_program(reader, target)
    if node is None:
        return left("the game program %s is not on the card" % target)
    raw = bytes(reader.read_file_bytes(node))
    from . import service_menu as SvM
    if SvM.MSEL_KEY in SvM.on_keys(project):            # PAD-2141: PRACTICE MODE only where the port lists modes
        why = practice_refusal(project, raw)
        if why:
            keys = {w[0] for w in practice_rows(project)}
            left(why, [k for k in (w[0] for w in wanted) if k in keys])
            wanted = [w for w in wanted if w[0] not in keys]
            if not wanted:
                return None
    if MS.QUIET_HOURS in [w[0] for w in wanted]:        # PAD-2415: only where the clock, volume and knocker are found
        why = quiet_refusal(raw) or quiet_no_port(project)
        if why:
            left(why, [MS.QUIET_HOURS])
            wanted = [w for w in wanted if w[0] != MS.QUIET_HOURS]
            if not wanted:
                return None
    if MS.PLAY_TIMES in [w[0] for w in wanted]:         # PAD-2470: only where the clock and the buttons are found
        from . import play_times as PT
        why = PT.refusal(raw) or quiet_no_port(project)
        if why:
            left(why, [MS.PLAY_TIMES])
            wanted = [w for w in wanted if w[0] != MS.PLAY_TIMES]
            if not wanted:
                return None
    if MS.RACE_BEST in [w[0] for w in wanted]:          # PAD-2531: only where the scores and the ball in play are found
        why = race_refusal(project, raw)
        if why:
            left(why, [MS.RACE_BEST])
            wanted = [w for w in wanted if w[0] != MS.RACE_BEST]
            if not wanted:
                return None
    asked = {w[0] for w in wanted} & {MS.CUSTOM_MENUS, MS.MENU_COUNTDOWN}
    lost = asked - {w[0] for w in start_rows(project, raw)} if asked else ()    # PAD-2371: rows that would do nothing
    if lost:
        left("PAD can't change this game's start menu that way yet", sorted(lost))
        wanted = [w for w in wanted if w[0] not in lost]
        if not wanted:
            return None
    try:
        out, settings, refused = grow(raw, wanted)
    except (MS.MenuSettingError, ValueError) as e:
        return left(e)
    for key, why in refused.items():
        left(why or "unknown", [key])
    if any(s.key == MS.CAPTIONS for s in settings):
        looks_left(refused, log)
    if not settings:
        return None
    rel = target[len("/games/"):] if target.startswith("/games/") else target.lstrip("/")
    os.makedirs(work, exist_ok=True)
    staged = os.path.join(work, "game_program")
    with open(staged, "wb") as f:
        f.write(out)
    for s in settings:
        _placed(s, names, log)
    return MenuPlan(rel, staged, settings)
