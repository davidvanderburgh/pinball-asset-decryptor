"""The shared custom-mode compiler for hosts with no mode runtime of their own (PAD-2162): Stern Spike 1 and Chicago
Gaming's remakes.

It turns a title's checked mode files (``tools/spooky_emu/modes/mkspkmodes.check_modes``: a list of ``key -> text``
dicts, ``title.cfg``'s defaults folded in) and the title's port (a JSON of the game's own names and their numbers:
``switch_ids``, ``lamp_ids``, ``coil_ids``, ``sound_ids``, the pulse each coil may take, its hold coils, its cabinet
switches) into ``padrules_data.h``: C initializers for ``tools/padvm/padrules.h``'s ``struct pr_mode``, which the
host builds into its runtime (the grown Spike 1 program, the CGC preload).  The C core does the rules; this does the
names, the numbers and the sums, so the runtime never parses text.

Handicap and difficulty (PAD-2130) and co-op (PAD-2137) are worked out here from ``title.cfg`` with pinHeck's own
sums (``tools/spooky_emu/modes/pinheck/pinheck.py`` ``level_rows`` / ``coop_style``).  Every host draws a settings page
for them on the game's display (``tools/padvm/padpage.h``, PAD-2450 and PAD-2519), which starts at these values:
:func:`page_table` is what it is told.  Inactivity pauses timers and the insert colours (PAD-2513) go the same way.
"""
import importlib.util
import os
import re
import struct

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CORE_H = os.path.join(REPO, "tools", "padvm", "padrules.h")
LAMP_MAP_H = os.path.join(REPO, "tools", "padvm", "lamp_map.h")         # PAD-2635: padrules.h includes it
QUIET_SDL_H = os.path.join(REPO, "tools", "padvm", "padquiet_sdl.h")      # quiet hours where a game plays through SDL
PAGE_H = os.path.join(REPO, "tools", "padvm", "padpage.h")          # the settings page, and the words it draws with
_ENGINE = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
PAGE_FILES = (PAGE_H, os.path.join(_ENGINE, "vm_total.h"), os.path.join(_ENGINE, "vm_words.h"))
MAX_MODES = 24
SW, LAMPS = 8, 24

#: the keys the C core does not do, on every host it runs on (the form hides them, the check refuses them); a host
#: adds its own (``host_not_here``).  Each one, why:
NOT_HERE = (
    # parity: these read the game's own mode globals or classes, which a Spike 1 program or a ROM has no table of
    "start_after", "in_place_of", "start_all", "start_all_count", "game_modes", "hold_multiballs", "allow_game_modes",
    # parity: an attract-menu game type and a ball held at a switch need the game's attract and ball code by name
    "game_type", "game_over", "start_at", "start_hold",
    # parity: the core runs one mode at a time, so a mode inside another has nothing to run in
    "inside",
    # parity: the game's own balls (its trough, its multiball) are its program's; the core only asks for a ball save
    "multiball", "multiball_until", "multiball_on", "auto_launch", "add_ball", "hold_ball",
    # parity: points taken away need a score the game lets go down; neither host has one
    "penalty",
    # parity: the hosts play the game's own sounds by number: no sound files, music, channels or mixing of ours
    "music", "music_files", "sound_files", "sound_channel", "sound_like", "music_like", "game_sounds", "music_duck",
    "sound_by_mode",
    # parity: the core starts a mode from its own switches, ends it with the ball and lights the lamps it names;
    # parity: PAD-2493 brought these to the makers whose runtime is a program of ours inside the game
    "starts_on", "select_title", "ends_on", "light_shots", "shot_lamp",
    # parity: a spoken score is a sound file of ours, which these games have no way to play
    "spoken_scores",
    # parity: the panel is drawn as dots on the game's DMD: no pictures, video, fonts, colours or boxes
    "picture", "picture_at", "video", "video_at", "video_loop", "video_end", "video_end_at",
    "font_title", "font_value", "font_timer",
    "title_color", "value_color", "timer_color", "panel_color", "panel_at", "title_at", "value_at", "timer_at", "hud",
    "progress", "progress_picture", "progress_at", "progress_seconds", "score_table", "score_table_title",
    "score_table_picture", "score_table_picture_at", "score_table_at", "score_table_panel_color",
    "score_table_title_color", "score_table_line_color", "score_table_font_title", "score_table_font_line",
    "score_table_every", "score_table_seconds",
    # parity: rows of ours cannot go in these games' own menus (the settings page holds only the core's own options)
    # parity: and the core has no competition or saved values for a row to switch
    "setting", "competition", "saved_progress", "musicmode",
    # parity: no score feed, attract items or online play reach these games' programs
    "online", "attract_item", "attract_every", "attract_champions",
    # parity: these games' mode runtime (tools/padvm/padrules.h) follows a form and has nothing for code to call
    "code",
)

_PH = []


def _pinheck():
    if not _PH:
        path = os.path.join(REPO, "tools", "spooky_emu", "modes", "pinheck", "pinheck.py")
        spec = importlib.util.spec_from_file_location("pad_padrules_pinheck", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PH.append(mod)
    return _PH[0]


class RulesError(ValueError):
    pass


def _words(v):
    return (v or "").replace(",", " ").split()


def _int(v, default=0):
    try:
        return int(str(v).strip().split()[0])
    except (ValueError, IndexError, AttributeError):
        return default


def _key(name):
    """A name as the checker matches it (mkspkmodes.token, lowercased)."""
    return "_".join(str(name or "").split()).lower()


def _ids(port, kind):
    """``{name: number}`` for one of the port's tables (``switch_ids`` ...), names as :func:`_key` writes them."""
    return {_key(k): int(v) for k, v in (port.get(kind + "_ids") or {}).items()}


def _one(port, kind, name, fn):
    got = _ids(port, kind).get(_key(name))
    if got is None:
        raise RulesError("%s: %s is not one of %s's %ss" % (fn, name, port.get("title", "this game"), kind))
    return got


def _list(port, kind, v, fn, cap):
    out = [_one(port, kind, w, fn) for w in _words(v)]
    if len(out) > cap:
        raise RulesError("%s: more than %d %ses in one list" % (fn, cap, kind))
    return out


def _sw(ids):
    return "{%d, {%s}}" % (len(ids), ", ".join(str(i) for i in ids) or "0")


def _snd(port, v, fn):
    v = (v or "").strip()
    return _one(port, "sound", v, fn) if v else -1


def _coil(port, v, fn, slot_ms=None):
    """``<coil> [ms]`` -> (number, ms): the pulse is the game's own for that coil, or shorter when one is asked."""
    w = _words(v)
    if not w:
        return -1, 0
    n = _one(port, "coil", w[0], fn)
    own = int({_key(k): v for k, v in (port.get("coil_pulse") or {}).items()}.get(_key(w[0]), 30))
    ms = _int(w[1], own) if len(w) > 1 else own
    return n, max(1, min(ms, own))


def _c_str(s):
    return '"%s"' % (s or "").replace("\\", "\\\\").replace('"', '\\"')


def _rgb(v):
    v = (v or "").strip().lstrip("#")
    try:
        return int(v[:6], 16) if len(v) >= 6 else 0xFFFFFF
    except ValueError:
        return 0xFFFFFF


#: switches a ball rests on or a flipper works, by their names in every port: no play, so the clocks may wait while one
#: closes (PAD-2513).  A port's ``cabinet_ids`` stay as they are: they also say what makes a playfield valid.
_REST = re.compile(r"^(trough(_.*|\d*)|shooter_(lane|exit)|plunger.*|outhole.*|[lr]_flip_(opto|prox))$")


def rest_ids(port):
    """The port's switches that are no play and not in its ``cabinet_ids`` (:data:`_REST`)."""
    cab = {int(n) for n in port.get("cabinet_ids") or ()}
    return sorted({n for k, n in _ids(port, "switch").items() if _REST.match(k)} - cab)


def access_values(title, port):
    """(idle pause 0/1, insert colours 0..2) as title.cfg asks and this game can do."""
    MJ, out = _pinheck()._mj(), set(port.get("keys_not_here") or ())
    idle = 1 if "idle_pause" not in out and MJ.idle_on(title) else 0
    bad, cvd = MJ.parse_colour_blind(title.get("colour_blind", ""))
    return idle, 0 if bad or "colour_blind" in out or not port.get("rgb_lamps") else cvd


def lamp_colours_value(title, port):
    """title.cfg's lamp_colours as the runtime parses it (tools/padvm/lamp_map.h), or "" (PAD-2635): off, nothing changed
    yet, or a game whose lamps have one color each."""
    if "lamp_colours" in (port.get("keys_not_here") or ()) or not port.get("rgb_lamps") \
            or not _pinheck()._mj().lamp_colours_on(title):
        return ""
    return ", ".join(i.strip().lower() for i in title["lamp_colours"].split(","))


def quiet_values(title, port):
    """(on 0/1, start, end, volume, knocker, shaker) for quiet hours (PAD-2545): the times in minutes, the volume as
    this game counts it (-1 half of what it is set to), and the two coils where the port names them (-1 none)."""
    MJ, ids = _pinheck()._mj(), _ids(port, "coil")
    coils = ids.get("knocker", -1), ids.get("shaker", -1)
    volume = MJ.quiet_volume(port)
    bad, got = MJ.parse_quiet(title.get("quiet_hours", ""))
    if bad or got is None or volume is None or "quiet_hours" in (port.get("keys_not_here") or ()):
        return (0, 0, 0, -1) + coils
    return (1, got[0], got[1], -1 if got[2] is None else min(got[2], volume[0])) + coils


PATTERNS = {"": 0, "solid": 0, "blink": 1, "pulse": 2, "chase": 3}
PANELS = {"": 1, "middle": 1, "bottom": 2, "top": 3, "none": 0}
EVENTS = {"ball_start": 1, "first_ball": 2, "last_ball": 4, "valid_playfield": 8}
HOLD_ON = {"": 0, "shots": 0, "start": 1}


def mode_c(m, port, names, title, title_max=0):
    """One ``struct pr_mode`` initializer for checked mode *m* (``names``: every mode's name, for start_needs)."""
    fn = m.get("file") or m.get("name") or "?"
    PH = _pinheck()
    name = m.get("name") or os.path.splitext(os.path.basename(fn))[0]
    shown = (m.get("title") or name).strip()
    if title_max:
        shown = shown[:title_max]
    start = _list(port, "switch", m.get("start"), fn, SW)
    shots = _list(port, "switch", m.get("shots") if (m.get("shots") or "").strip() else m.get("start"), fn, SW)
    ev = 0
    for w in _words(m.get("start_on")):
        if w not in EVENTS:
            raise RulesError("%s: start_on %s cannot be told here" % (fn, w))
        ev |= EVENTS[w]
    needs, needs_ball = -1, 0
    nw = _words(m.get("start_needs"))
    if nw:
        if nw[0] not in names:
            raise RulesError("%s: start_needs %s is not one of these modes" % (fn, nw[0]))
        needs, needs_ball = names.index(nw[0]), 1 if (nw[1:] or ["game"])[0] == "ball" else 0
    at = []
    for line in (m.get("sound_at") or "").splitlines():
        w = line.split()
        if len(w) >= 2:
            at.append((_int(w[0]), _snd(port, w[1], fn)))
    sp = []
    for line in (m.get("shot_points") or "").splitlines():
        w = line.split()
        if len(w) >= 2:
            sp.append((_list(port, "switch", " ".join(w[:-1]), fn, SW), _int(w[-1])))
    also = []
    for line in (m.get("start_also") or "").splitlines():
        w = line.split()
        if w:
            cnt = _int(w[-1], 0) if w[-1].isdigit() else 1
            sws = w[:-1] if w[-1].isdigit() else w
            also.append((_list(port, "switch", " ".join(sws), fn, SW), max(1, cnt)))
    lamps = _list(port, "lamp", m.get("lamps"), fn, LAMPS)
    coils = [_coil(port, m.get(k), fn) for k in ("coil_start", "coil_shot", "coil_complete")]
    hold, hold_ms, hold_mode, hold_on = -1, 0, 0, []
    hw = _words(m.get("coil_hold"))
    if hw:
        if _key(hw[0]) not in {_key(c) for c in port.get("coil_holds") or ()}:
            raise RulesError("%s: %s is not one of %s's hold coils" % (fn, hw[0], port.get("title")))
        hold, hold_ms = _one(port, "coil", hw[0], fn), max(100, min(_int(hw[1] if len(hw) > 1 else 1000), 5000))
        ho = (m.get("coil_hold_on") or "").strip()
        if ho in HOLD_ON:
            hold_mode = HOLD_ON[ho]
        else:
            hold_mode, hold_on = 2, _list(port, "switch", ho, fn, SW)
    once = {"ball": 1, "game": 2}.get((m.get("start_once") or "").strip(), 0)
    b = PH.bases(m)
    rows = PH.level_rows(m, title)
    levels = any(r != rows[0] for r in rows) or rows[0]["seconds"] != b["seconds"] or \
        rows[0]["complete"] != b["complete"] or rows[0]["start_count"] != b["start_count"] or \
        rows[0]["ball_save"] != b["ball_save"]
    combo = _list(port, "switch", m.get("start_combo"), fn, SW)
    f = []
    f.append(".name = %s, .title = %s" % (_c_str(name), _c_str(shown)))
    f.append(".start = %s, .shots = %s, .end_shots = %s, .combo = %s, .hold_on = %s" % (
        _sw(start), _sw(shots), _sw(_list(port, "switch", m.get("end_shots"), fn, SW)), _sw(combo), _sw(hold_on)))
    f.append(".start_count = %d, .seconds = %d, .complete = %d" % (b["start_count"], b["seconds"], b["complete"]))
    f.append(".reset_ball = %d, .once = %d, .start_on = %d, .panel = %d, .start_max = %d, .cooldown = %d, "
             ".rising = %d, .combo_s = %d" % (
                 1 if (m.get("start_count_reset") or "").strip() == "ball" else 0, once, ev,
                 PANELS.get((m.get("panel") or "").strip(), 1), min(_int(m.get("start_max")), 255),
                 min(_int(m.get("cooldown")), 255), 1 if (m.get("points_ladder") or "").strip() == "rising" else 0,
                 min(_int(m.get("combo_seconds"), 5), 255)))
    f.append(".needs = %d, .needs_ball = %d" % (needs, needs_ball))
    f.append(".points = %du, .complete_points = %du, .start_score = %du" % (
        _int(m.get("points"), 1000000), _int(m.get("complete_points")), _int(m.get("start_score"))))
    f.append(".snd_start = %d, .snd_shot = %d, .snd_complete = %d, .snd_end = %d" % tuple(
        _snd(port, m.get(k), fn) for k in ("sound_start", "sound_shot", "sound_complete", "sound_end")))
    f.append(".shot_every = %d, .n_at = %d, .n_sp = %d, .n_also = %d" % (
        min(_int(m.get("sound_shot_every")), 255), len(at[:8]), len(sp[:8]), len(also[:3])))
    if at:
        f.append(".at = {%s}" % ", ".join("{%d, %d}" % a for a in at[:8]))
    if sp:
        f.append(".sp = {%s}" % ", ".join("{%s, %du}" % (_sw(s), p) for s, p in sp[:8]))
    if also:
        f.append(".also = {%s}" % ", ".join("{%s, %d}" % (_sw(s), c) for s, c in also[:3]))
    f.append(".n_lamps = %d, .pattern = %d, .blink = %d, .ball_save = %d" % (
        len(lamps), PATTERNS.get((m.get("lamp_pattern") or "").strip(), 0), min(_int(m.get("lamp_blink")), 10),
        b["ball_save"]))
    if lamps:
        f.append(".lamps = {%s}" % ", ".join(str(n) for n in lamps))
    f.append(".lamp_rgb = 0x%06X" % _rgb(m.get("lamp_color")))
    f.append(".coil = {%d, %d, %d}, .coil_ms = {%d, %d, %d}" % tuple([c[0] for c in coils] + [c[1] for c in coils]))
    f.append(".hold_coil = %d, .hold_ms = %d, .hold_mode = %d, .levels = %d" % (hold, hold_ms, hold_mode,
                                                                                 1 if levels else 0))
    if levels:
        f.append(".lv = {%s}" % ", ".join("{%d, %d, %d, %d}" % (r["seconds"], r["complete"], r["start_count"],
                                                                  r["ball_save"]) for r in rows))
    return "    { " + ",\n      ".join(f) + " }"


def data_h(modes, port, title=None, title_max=0, var="PR_DATA"):
    """``padrules_data.h``'s text: ``static const struct pr_data <var>`` for *modes* on *port*'s title.  Raises
    :class:`RulesError` (in words for the person) when a name or a key cannot be built for this game."""
    if len(modes) > MAX_MODES:
        raise RulesError("more than %d modes" % MAX_MODES)
    title = title if title is not None else ((modes[0].get("_title") if modes else None) or {})
    names = [m.get("name") or os.path.splitext(os.path.basename(m.get("file") or "?"))[0] for m in modes]
    used = sorted({k for m in modes for k in m if k in NOT_HERE or k in (port.get("keys_not_here") or ())
                   and (m.get(k) or "").strip()})
    if used:
        raise RulesError("%s cannot do %s" % (port.get("title", "this game"), ", ".join(used)))
    body = ",\n".join(mode_c(m, port, names, title, title_max) for m in modes)
    cab = [int(n) for n in port.get("cabinet_ids") or ()]
    coop = _pinheck().coop_style(title)
    idle, cvd = access_values(title, port)
    colours, rest = lamp_colours_value(title, port), rest_ids(port)
    game = "%s %s" % (port.get("title", ""), port.get("version", ""))
    return ("/* padrules_data.h - written by pinball_decryptor/core/padrules.py (PAD-2162): %d mode(s) for %s */\n"
            "static const struct pr_mode %s_MODES[%d] = {\n%s\n};\n"
            "static const int16_t %s_CAB[%d] = {%s};\n"
            "static const int16_t %s_REST[%d] = {%s};\n"
            "static const struct pr_data %s = {PR_MAGIC, %d, %d, %s, %s_MODES, %d, %s_CAB, %d, %d, %d, %s_REST, "
            "%d, %d, %d, %d, {%d, %d}, %s};\n" % (
                len(modes), game.strip(), var, max(1, len(modes)), body or "    {0}", var, max(1, len(cab)),
                ", ".join(str(c) for c in cab) or "0", var, max(1, len(rest)), ", ".join(map(str, rest)) or "0",
                var, len(modes), coop, _c_str(game.strip()), var, len(cab), var, idle, cvd, len(rest), var,
                *quiet_values(title, port), _c_str(colours) if colours else 0))


def page_table(modes, port, title=None):
    """The settings page's table (padrules.h ``struct pr_page``): ``(rows, start, left, right, takes)``, which are the
    rows title.cfg asks for, what each starts at, the numbers of the two flipper buttons as this host reads them, and
    which modes take the handicap and the difficulty."""
    PH = _pinheck()
    title = title if title is not None else ((modes[0].get("_title") if modes else None) or {})
    hc_on, hc, df_on, df = PH.levels_of(title)
    bad, coop = PH._mj().parse_coop(title.get("coop", ""))
    coop = (False, 0) if bad else coop
    ids = port.get("switch_ids") or {}
    left, right = port.get("flippers") or (ids.get("l_flipper_button", -1), ids.get("r_flipper_button", -1))
    idle, cvd = access_values(title, port)
    rows = ((1 if hc_on else 0) | (2 if df_on else 0) | (4 if coop[0] else 0) | (8 if idle else 0)
            | (16 if cvd else 0) | (32 if quiet_values(title, port)[0] else 0))
    look = PH._mj().parse_captions(title.get("captions", ""))[1] if port.get("maker") == "s1m" else None
    rows |= 192 if look else 0                      # PAD-2489: Captions and Caption Place, this host's two rows more
    start = list(hc) + [df, coop[1] if coop[0] else 0, idle, cvd, 0]       # Quiet Hours starts Off
    if look:                                         # and so does Captions; its place as title.cfg has it
        start += [0, look["place"]]
    practice = practice_rows(modes, port, title)
    if practice:                                     # no mode picked, no ball save, Auto Quit at its default
        rows |= practice
        start += [0] * (11 - len(start)) + [0, 0, 3]             # core/practice.py QUIT_DEFAULT in its QUIT_STEPs
    if port.get("no_page"):                          # this host draws no page: title.cfg's values are the values
        rows = 0
    if rows and min(left, right) < 0:
        raise RulesError("%s's flipper buttons are not known, so its settings page could not be opened"
                         % port.get("title", "this game"))
    takes = sum(1 << i for i, m in enumerate(modes) if (m.get("use_handicap") or "yes").strip().lower() != "no")
    return rows, start, left, right, takes


def practice_rows(modes, port, title=None):
    """PAD-2745: the settings page's practice rows (padpage.h PG_PRAC, PG_PRAC_SAVE), 0 with title.cfg's ``practice``
    off or nothing to practice: no mode in *modes* and none of the game's own (the port's "practice" list)."""
    # parity: practice starts a ball and ends a game through calls named in Spike 1 programs; a ROM names none
    if port.get("maker") != "s1m" or port.get("no_page") or not (modes or port.get("practice")):
        return 0
    title = title if title is not None else ((modes[0].get("_title") if modes else None) or {})
    if not _pinheck()._mj().parse_practice(title.get("practice", ""))[1]:
        return 0
    return 256 | (0 if "ball_save" in (port.get("keys_not_here") or ()) else 512)


def page_h(modes, port, title=None):
    """:func:`page_table` as C, for the end of ``padrules_data.h``."""
    rows, start, left, right, takes = page_table(modes, port, title)
    title = title if title is not None else ((modes[0].get("_title") if modes else None) or {})
    # PR_NAMED (PAD-2690): the Handicap option is on, so a player's name may bring a level. Not a row of the page: Pulp
    # Fiction has the option and no page.
    return "#define PR_NAMED %d\nstatic const struct pr_page PR_PAGE = {%d, {%s}, %d, %d, 0x%Xu, {%s}};\n" % (
        _pinheck().levels_of(title)[0], rows, ", ".join(str(n) for n in start), left, right, takes, ", ".join(map(str, page_shares(modes, title))))


def page_shares(modes, title=None):
    """PAD-2496: the time share of each handicap level (title.cfg's handicap_levels), -3 to +3."""
    title = title if title is not None else ((modes[0].get("_title") if modes else None) or {})
    return _pinheck()._mj().level_shares(title)


# ---------------------------------------------------------------------------- the same data without a compiler

_INIT = re.compile(r'\s*(?:(\.\w+)\s*=|("(?:[^"\\]|\\.)*")|(-?0x[0-9A-Fa-f]+|-?\d+)u?|([{},]))')


def _c_value(text, at=0):
    """One C initializer of :func:`mode_c`'s own writing at *text*[*at*]: a number, a string, a list or a dict."""
    m = _INIT.match(text, at)
    if m.group(2):
        return re.sub(r"\\(.)", r"\1", m.group(2)[1:-1]), m.end()
    if m.group(3):
        return int(m.group(3), 0), m.end()
    if m.group(4) != "{":
        raise RulesError("the modes' data could not be packed")
    at, rows, fields = m.end(), [], {}
    while True:
        m = _INIT.match(text, at)
        if m.group(4) == "}":
            return fields or rows, m.end()
        if m.group(4) == ",":
            at = m.end()
        elif m.group(1):
            fields[m.group(1)[1:]], at = _c_value(text, m.end())
        else:
            v, at = _c_value(text, at)
            rows.append(v)


def _layout(bits=64):
    """``padrules.h``'s ``struct pr_mode`` and ``pr_data`` as a little-endian machine keeps them, with
    addresses of *bits* bits."""
    import ctypes as C
    base = C.LittleEndianStructure
    U8, I8, U16, I16, U32 = C.c_uint8, C.c_int8, C.c_uint16, C.c_int16, C.c_uint32
    ADDR = U32 if bits == 32 else C.c_uint64

    def struct_of(name, *fields):
        return type(name, (base,), {"_fields_": [(n, t) for names, t in fields for n in names.split()]})

    sw = struct_of("pr_sw", ("n", U8), ("id", I16 * SW))
    lrow = struct_of("pr_lrow", ("seconds complete start_count", U16), ("ball_save", U8))
    at = struct_of("pr_at", ("secs", U16), ("snd", I16))
    sp = struct_of("pr_sp", ("sw", sw), ("points", U32))
    also = struct_of("pr_also", ("sw", sw), ("count", U8))
    mode = struct_of(
        "pr_mode", ("name title", ADDR), ("start shots end_shots combo hold_on", sw),
        ("start_count seconds complete", U16),
        ("reset_ball once start_on panel start_max cooldown rising combo_s", U8), ("needs needs_ball", I8),
        ("points complete_points start_score", U32), ("snd_start snd_shot snd_complete snd_end", I16),
        ("shot_every n_at n_sp n_also", U8), ("at", at * 8), ("sp", sp * 8), ("also", also * 3),
        ("n_lamps pattern blink ball_save", U8), ("lamps", I16 * LAMPS), ("lamp_rgb", U32), ("coil", I16 * 3),
        ("coil_ms", U16 * 3), ("hold_coil", I16), ("hold_ms", U16), ("hold_mode levels", U8), ("lv", lrow * 4))
    data = struct_of("pr_data", ("magic", U32), ("count coop", U8), ("game mode", ADDR), ("n_cab", U8), ("cab", ADDR),
                     ("idle_pause colour_blind n_rest", U8), ("rest", ADDR), ("quiet", U8),
                     ("quiet_start quiet_end quiet_volume", I16), ("quiet_coil", I16 * 2), ("lamp_colours", ADDR))
    return C, mode, data


def _fill(C, to, v):
    """Put the parsed initializer *v* into the ctypes structure or array *to*."""
    if isinstance(to, C.Array):
        rows = enumerate(v)
    elif isinstance(v, dict):
        rows = v.items()
    else:
        rows = zip([f[0] for f in to._fields_], v)
    for k, x in rows:
        if isinstance(x, (list, dict)):
            _fill(C, to[k] if isinstance(to, C.Array) else getattr(to, k), x)
        elif isinstance(to, C.Array):
            to[k] = x
        else:
            setattr(to, k, x)


# padrules.h's struct pr_page as the libraries read it.  PAD-2755: its rows are two bytes since PAD-2745; packed as one,
# every value after them was read from the place before its own.
PAGE_LAYOUT = "<H9bx2hI7Bx"


def data_blob(modes, port, title=None, title_max=0, bits=64):
    """:func:`data_h`'s data already compiled for a little-endian machine of *bits* bits, for a game PAD has no compiler for
    (PAD-2384): a header, the places that hold a distance into the data (the library turns them into addresses), and
    the data with the settings page's table in it (PAD-2519).  ``lamp_rgb`` is 0 for a mode that names no colour, so its lamps keep their own."""
    text = data_h(modes, port, title, title_max)
    C, Mode, Data = _layout(bits)
    body = text[text.index("= {\n") + 2:]
    rows = _c_value(body)[0] if modes else []
    cab, rest = [int(n) for n in port.get("cabinet_ids") or ()], rest_ids(port)
    coop = int(re.search(r"\{PR_MAGIC, \d+, (\d+)", text).group(1))
    idle, cvd = (int(n) for n in re.search(r"_CAB, (\d+), (\d+), \d+, \w+_REST,", text).groups())
    out, places = bytearray(C.sizeof(Data) + C.sizeof(Mode) * len(modes)), []

    def add(raw, align=1):
        out.extend(bytes(-len(out) % align))
        at = len(out)
        out.extend(raw)
        return at

    for i, (m, row) in enumerate(zip(modes, rows)):
        at, st = C.sizeof(Data) + i * C.sizeof(Mode), Mode()
        row = dict(row, name=add(row["name"].encode("utf-8") + b"\0"), title=add(row["title"].encode("utf-8") + b"\0"))
        if not (m.get("lamp_color") or "").strip():
            row["lamp_rgb"] = 0
        _fill(C, st, row)
        out[at:at + C.sizeof(Mode)] = bytes(st)
        places += [at + Mode.name.offset, at + Mode.title.offset]
    asked = title if title is not None else ((modes[0].get("_title") if modes else None) or {})
    quiet, colours = quiet_values(asked, port), lamp_colours_value(asked, port)
    d = Data(magic=0x34524450, count=len(modes), coop=coop, mode=C.sizeof(Data), n_cab=len(cab), idle_pause=idle,
             colour_blind=cvd, n_rest=len(rest), quiet=quiet[0], quiet_start=quiet[1], quiet_end=quiet[2],
             quiet_volume=quiet[3], quiet_coil=quiet[4:])
    d.game = add(("%s %s" % (port.get("title", ""), port.get("version", ""))).strip().encode("utf-8") + b"\0")
    d.cab = add(struct.pack("<%dh" % len(cab), *cab) or b"\0\0", 2)
    d.rest = add(struct.pack("<%dh" % len(rest), *rest) or b"\0\0", 2)
    places += [Data.game.offset, Data.mode.offset, Data.cab.offset, Data.rest.offset]
    if colours:
        d.lamp_colours = add(colours.encode("ascii") + b"\0")
        places.append(Data.lamp_colours.offset)
    out[:C.sizeof(Data)] = bytes(d)
    rows, start, left, right, takes = page_table(modes, port, title)
    page = struct.pack(PAGE_LAYOUT, rows, *start, left, right, takes, *page_shares(modes, title))
    page_at = add(page, 4)
    out.extend(bytes(-len(out) % 8))
    at = (32 + 4 * len(places) + 7) & ~7
    head = b"PRB2" + struct.pack("<7I", C.sizeof(Data), C.sizeof(Mode), len(page), page_at, len(places), at, len(out))
    return (head + struct.pack("<%dI" % len(places), *places)).ljust(at, b"\0") + bytes(out)


_MK = []


def mk():
    """tools/spooky_emu/modes/mkspkmodes.py, the shared mode-file checker."""
    if not _MK:
        path = os.path.join(REPO, "tools", "spooky_emu", "modes", "mkspkmodes.py")
        spec = importlib.util.spec_from_file_location("pad_padrules_mkspkmodes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MK.append(mod)
    return _MK[0]


def checked_port(port):
    """*port* with the core's :data:`NOT_HERE` added to its own ``keys_not_here``, as the checker reads it."""
    p = dict(port)
    p["keys_not_here"] = sorted(set(p.get("keys_not_here") or ()) | set(NOT_HERE))
    return p


def check(mode_dir, port):
    """(modes, problems): *mode_dir*'s modes checked for *port*'s game, then compiled, so a name or value the C core
    cannot be given is a problem here too, not only at the build."""
    p = checked_port(port)
    modes, problems = mk().check_modes(mode_dir, p, blocks=False)
    title = mk()._title_of(mode_dir)                    # handicap, difficulty and coop: worked out at the build
    for m in modes:
        m["_title"] = title
    if not problems:
        try:
            data_h(modes, p)
        except RulesError as e:
            problems = list(problems) + [str(e)]
    return modes, problems
