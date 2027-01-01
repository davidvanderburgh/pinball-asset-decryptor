"""JJP custom modes made of blocks (PAD-1384): the program the Blocks editor edits, and the C++
it makes.

On Stern a blocks mode is C the build compiles (plugins/stern/block_modes.py); on a Jersey Jack
game it is C++ against the JJP mode SDK's ``tools/jjp_emu/modes/sdk/jjp_mode.h``, which the
runtime (jjpmodes.so, inside the game) loads beside the mode file.  A blocks mode is three files
in the title's mode folder:

* ``<n>_<slug>.mode`` - its settings (name, start, scoring shots, seconds, sounds, lamps,
  screen): the same form every JJP mode has, with ``code = <slug>``;
* ``<slug>.blocks.json`` - the program below;
* ``<slug>.cpp`` - what the program makes, written again at every change (``to_cpp``); the app
  builds it to ``<slug>.so`` (mkjjpmodes.py code) before a check, a stick or an ISO.

The program (the Stern program's shape, with JJP's own hats and blocks)::

    {"format": 1,
     "vars": [{"name": "bonus", "reset": "mode" | "kept" | "saved" | "saved_all"}],   (PAD-2133: saved ones are kept
                                                          on the machine over games: each player's, or everyone's)
                                                         ("start": 3 = the number it holds first and goes back to
                                                          at each reset, PAD-2266; none = 0)
     "timers": [{"name": "hurry"}],                                   (PAD-2040, only when it has some)
     "menus": [{"name", "title", "items", "default", "seconds", "hold", "color"}],   (PAD-2040)
     "scripts": [{"hat": {"kind": ...}, "do": [statement, ...]}]}

hats: mode_start, mode_end, shot {shot: <switch>, when: running | idle | any}, any_shot (a scoring
shot the form scored), every {seconds}, seconds_left {seconds}, played {mode: <the game's mode or
multiball, a global or class>, when: started | ended} (PAD-1512: the game's own, in a game,
whether this mode runs or not).
PAD-2040 (Spike 2's catalogue, as far as the JJP hooks reach; JM_API 14): switch {when} (any
switch), ball_end, drain, timer_done {timer}, combo {name, shots: [switch or [switches]],
seconds, when}, menu_pick {menu}, video_done (its video mode played to its end).
PAD-2234: var_changed {var, test: any | is, value, when} (the variable changed, or became value; its value at the
start of the mode, or read back as saved, is not a change).
PAD-2743 (API 20): ball_saved {when} (once for each ball a ball save gave back). ball_save's options
are core/ball_save.py's; ball_save_stop; condition ball_save_on.
PAD-2789 (API 22): drop_hit {what: a bank of block_drops.py or "*", when} (once for each drop target hit).
PAD-2748 (API 23): condition drops {what: a bank or "*", target: 1 and up, 0 = the whole bank, state: down | some | up}.
statements: start_mode (from a script that runs while it is not running), end_mode, add_time {seconds},
set_time {seconds, at_least}, multiball {balls, save}, ball_save {seconds}, score {points},
set {var, value}, change {var, by}, if {cond, then, else}, jjp_sound {sound}, jjp_lamp {lamp,
color, blink}, jjp_lamp_off {lamp}, jjp_title {text, value}, jjp_coil {coil, ms}, log {text},
drop {what: a group of block_drops.py or "*", to: up | down} (PAD-2691),
or log {what: data, text, value}: a value or a condition's state, named by text (PAD-2413).
PAD-2040: light_mode {shot, lamp, color, blink}, unlight_mode, lights_off, jjp_lamp_fade {lamp,
color, ms}, light_show {strip, lamps, first, last, fx, color, color2, ms, size}, light_show_off
{strip}, flippers {to}, hold_ball {to}, set_hits {shot, value}, score_weapon {points},
timer_start {timer, ms}, timer_stop {timer}, menu_open {menu}, menu_close {menu}, words {text,
value, color}, hud_text {which, text, value}, hud_counter {counter, label, value}, hud_award
{text, value, sub, seconds}, panel {show}, game_sounds {which}, music_duck {keep}, clip {clip,
where}, sound {sound} (a file of its own), music {bed} (one of its own, "" = its own music).
values: num {v}, var {name}, hits {shot} (a switch's hits this run), scored (the form's scoring
shots made), total, secs_left, all_played (its start_all modes the player up has played, PAD-1512),
balls (the balls in play now, PAD-2010), op {op, a, b}; PAD-2040: player, timer_left {timer} (ms),
combo_chain, combo_steps {combo}, menu_pick {menu}, video_result {what}, weapon_mult, setting {key}.
conditions: cmp {op, a, b}, and, or, not, running; PAD-2040: can_start, lit, stock, played {mode},
lamp_fitted {lamp}, video_playing.
"""
import json
import os
import re

try:
    from ...core import row_marks as RM
except ImportError:      # loaded by its path (tools/pb_modes/pbblocks.py jb()): the helpers from their own file
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("pad_row_marks", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "row_marks.py"))
    RM = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(RM)
    _spec = _ilu.spec_from_file_location("pad_block_change", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "block_change.py"))
    BC = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(BC)
    _spec = _ilu.spec_from_file_location("pad_block_vars", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "block_vars.py"))
    BV = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(BV)
    _spec = _ilu.spec_from_file_location("pad_block_watch", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "block_watch.py"))
    BW = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(BW)
    MY = BW.MY
    _spec = _ilu.spec_from_file_location("pad_block_words", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "block_words.py"))
    BWD = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(BWD)
    _spec = _ilu.spec_from_file_location("pad_ball_save", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "ball_save.py"))
    BS = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(BS)
    _spec = _ilu.spec_from_file_location("pad_block_drops", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "block_drops.py"))
    DR = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(DR)
else:
    from ...core import ball_save as BS
    from ...core import block_change as BC
    from ...core import block_vars as BV
    from ...core import block_watch as BW
    from ...core import block_words as BWD
    from ...core import my_blocks as MY
    from . import block_drops as DR

FORMAT = 1
HATS = ("mode_start", "mode_end", "shot", "any_shot", "every", "seconds_left", "played",
        # PAD-2040: Spike 2's, on the JJP runtime's API 14 (always, ball, button)
        "switch", "ball_end", "drain", "timer_done", "combo", "menu_pick", "video_done",
        # PAD-2042: Spike 2's When the game starts one of its modes (ours runs in its place), API 15
        "game_mode",
        # PAD-2234: Spike 2's When a variable changes, polled in always()
        "var_changed",
        # PAD-2743: Spike 2's When a ball is saved (given back by any ball save), API 20
        "ball_saved",
        # PAD-2789: Spike 2's When a drop target is hit (any of them, or any of one bank), API 22
        "drop_hit")
OPS = ("start_mode", "end_mode", "add_time", "set_time", "multiball", "ball_save", "score", "set",
       "change", "if", "jjp_sound", "jjp_lamp", "jjp_lamp_off", "jjp_title", "jjp_coil", "log",
       # PAD-2040
       "light_mode", "unlight_mode", "lights_off", "jjp_lamp_fade", "light_show", "light_show_off",
       "flippers", "hold_ball", "set_hits", "score_weapon", "timer_start", "timer_stop",
       "menu_open", "menu_close", "words", "hud_text", "hud_counter", "hud_award", "panel",
       "game_sounds", "music_duck", "clip", "sound", "music",
       # PAD-2042
       "place_pass",
       # PAD-2369: Spike 2's light shows by place, the game's own shows, the gauge, the panel's number, online counts
       "show", "game_show", "hud_gauge", "hud_progress", "online_add",
       # PAD-2743: a ball save's last flash and grace, now
       "ball_save_stop",
       # PAD-2691: drop targets stood back up, or knocked down (block_drops.py)
       "drop",
       # PAD-2711: a block of the user's own (core/my_blocks.py): its stack is put in its place before anything is made
       "my")
VALUES = ("num", "var", "hits", "scored", "total", "secs_left", "all_played", "balls", "op",
          "player", "timer_left", "combo_chain", "combo_steps", "menu_pick", "video_result",
          "weapon_mult", "setting")
CONDS = ("cmp", "and", "or", "not", "running",
         "can_start", "lit", "stock", "played", "lamp_fitted", "video_playing",
         "ball_save_on",      # PAD-2743: a ball that drains now is given back
         "drops")             # PAD-2748: a drop target, a bank or every one is down, partly down or up (API 23)
RESETS = ("mode", "kept", "saved", "saved_all")
#: PAD-2133: the resets kept on the machine over games and power cycles (Stern's PAD-1402 saved progress)
SAVED_RESETS = ("saved", "saved_all")
WHEN = ("running", "idle", "any")
ARITH = {"+": "+", "-": "-", "*": "*", "/": "/",
         "&": "&", "|": "|", "^": "^", "&~": "& ~", "<<": "<<", ">>": ">>"}     # PAD-2267: bits (core/block_change.py)
CMPS = {"<": "<", "<=": "<=", "=": "==", "!=": "!=", ">=": ">=", ">": ">"}
SUFFIX = ".blocks.json"

MAX_TIMERS = 8
MENUS_MAX = 2
MENU_ITEMS_MAX = 12
MENU_TITLE_MAX = 32
MENU_ITEM_MAX = 28
MENU_SECONDS_MIN, MENU_SECONDS_MAX, MENU_SECONDS = 3, 60, 10
MENU_COLOR = "#ffb000"
MENU_HOLDS = ("lane", "scoop", "none")      # JJP: "lane" and "scoop" both hold every ball (jm_hold_ball)
COMBOS_MAX = 8
COMBO_STEPS_MAX = 6
STRIPS = 16
TEXT_MAX = 60
#: light show effects (jjp_mode.h JM_FX_*)
FX = {"dark": 0, "fill": 1, "chase": 2, "wave": 3, "rise": 4, "drain": 5, "breathe": 6}
#: PAD-2036/2369: Spike 2's drawn light shows as every other maker's runtime takes them (tools/jjp_emu/blkshow.h's
#: BS_* and BS_GI_* in this order), and the gauge's pips
FX_ORDER = ("burst", "implode", "sweep_up", "sweep_down", "sweep_lr", "sweep_rl", "spin", "rainbow", "strobe",
            "sparkle", "fire", "pulse", "chase", "fade", "bolts", "spiral_out", "spiral_in", "ripple", "bounce",
            "fade_in", "solid")
GI_ORDER = ("keep", "dark", "flash")
GAUGE_MAX, GAUGE_PIPS, GAUGE_COLOR = 12, 5, "#ff7800"
VIDEO_RESULTS = {"won": "(long long)jm_video_outcome()", "score": "jm_video_score()", "paid": "jm_video_paid()"}
#: the stage's text lines the blocks use (16 lines, API 13): words, HUD, award, menu
LINE_WORDS, LINE_HUD, LINE_COUNTER, LINE_AWARD, LINE_AWARD_SUB, LINE_MENU = 0, 1, 2, 5, 6, 10
LAYER_FULL, LAYER_BEHIND = 11, 0
FILE_RE = re.compile(r"^[^/\\:*?\"<>|]+\.[A-Za-z0-9]{2,5}$")
#: scripts that run while the mode is not running, where Start the mode can start it
IDLE_HATS = ("played", "timer_done", "ball_end", "drain", "game_mode")


# ============================================================================ the program
def _norm_menus(ms):
    out = []
    for m in (ms if isinstance(ms, list) else [])[:MENUS_MAX + 2]:
        if not isinstance(m, dict):
            continue
        items = [str(i if i is not None else "").strip()[:MENU_ITEM_MAX]
                 for i in (m.get("items") if isinstance(m.get("items"), list) else [])][:MENU_ITEMS_MAX + 4]
        d = _int(m.get("default"), 1)
        secs = _int(m.get("seconds"), MENU_SECONDS)
        color = str(m.get("color") or MENU_COLOR)
        out.append({"name": str(m.get("name") or "").strip()[:24], "title": str(m.get("title") or "").strip()[:MENU_TITLE_MAX],
                    "items": items, "default": d if 1 <= d <= max(1, len(items)) else 1,
                    "seconds": max(MENU_SECONDS_MIN, min(MENU_SECONDS_MAX, secs)),
                    "hold": m.get("hold") if m.get("hold") in MENU_HOLDS else "lane",
                    "color": color if re.match(r"^#[0-9a-fA-F]{6}$", color) else MENU_COLOR})
    return out


def _norm_shows(shows):
    """PAD-2036: the program's own light shows ([{name, steps, repeat}], Spike 2's): kept as they are, the checks of
    the game that plays them say what is wrong with one."""
    out = []
    for s in (shows if isinstance(shows, list) else [])[:40]:
        if not isinstance(s, dict):
            continue
        steps = [dict(st) for st in (s.get("steps") if isinstance(s.get("steps"), list) else []) if isinstance(st, dict)]
        out.append({"name": str(s.get("name") or "").strip()[:24], "steps": steps[:64],
                    "repeat": max(0, min(10, _int(s.get("repeat"), 1)))})
    return out


def normalize(program):
    """A program as the editor and to_cpp read it: every list there, unknown things dropped."""
    p = dict(program or {})
    out = {"format": FORMAT}
    vars_ = []
    seen = set()
    for v in p.get("vars") or []:
        name = str((v or {}).get("name") or "").strip()[:BV.NAME_MAX]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        vars_.append({"name": name, "reset": v.get("reset") if v.get("reset") in RESETS else "mode"})
        if BV.given(v):                                  # PAD-2266: kept as typed: problems() says when it is no number
            vars_[-1]["start"] = v["start"]
    out["vars"] = vars_
    timers = [{"name": str((t or {}).get("name") or "").strip()[:BV.NAME_MAX]}
              for t in (p.get("timers") if isinstance(p.get("timers"), list) else [])[:MAX_TIMERS + 2] if isinstance(t, dict)]
    if timers:
        out["timers"] = timers
    menus = _norm_menus(p.get("menus"))
    if menus:
        out["menus"] = menus
    shows = _norm_shows(p.get("shows"))                  # PAD-2036: a Pinball Brothers mode's drawn light shows
    if shows:
        out["shows"] = shows
    out["scripts"] = [{"hat": dict((s or {}).get("hat") or {}), "do": list((s or {}).get("do") or [])}
                      for s in p.get("scripts") or [] if ((s or {}).get("hat") or {}).get("kind") in HATS]
    own = MY.clean(p.get(MY.KEY))                        # PAD-2711: the blocks of the user's own it uses
    if own:
        out[MY.KEY] = own
    return out


def flat(program):
    """PAD-2711: *program* as it is built, checked and played: each block of the user's own replaced by its stack
    (core/my_blocks.py). Never what is saved or edited."""
    prog = normalize(program)
    out = MY.expand(prog)
    return prog if out is prog else normalize(out)


def uses_saved(program):
    """PAD-2133: whether *program* keeps a variable on the machine over games (saved progress)."""
    return any(isinstance(v, dict) and v.get("reset") in SAVED_RESETS for v in MY.expand(program or {}).get("vars") or [])


def start_of(v):
    """PAD-2266: where variable *v* starts (0 when it does not say)."""
    return BV.start(v) or 0


def start_line(vars_):
    """PAD-2266: the runtimes' config line of where *vars_* start, ``bstart <number> ...`` (one each, in bvars' order),
    in a list; [] when all start at 0, so such a mode's config reads as it always did."""
    starts = [start_of(v) for v in vars_]
    return ["bstart %s" % " ".join("%d" % n for n in starts)] if any(starts) else []


def saved_key(slug, name):
    """PAD-2133: a saved variable's key in the machine's store, as Stern's (PAD-1402): ``<slug>:<name>``, letters,
    digits and _ around the colon, 47 at most (padsaved.h's PS_KEY_MAX; block_vars.saved_key)."""
    return BV.saved_key(re.sub(r"[^a-z0-9]", "_", str(slug or "").lower())[:22], name)


def saved_vars(program, slug):
    """PAD-2133: ``[(index, key, for everyone)]`` of *program*'s saved variables (*slug*: its mode's)."""
    return [(i, saved_key(slug, v["name"]), v["reset"] == "saved_all")
            for i, v in enumerate(flat(program)["vars"]) if v["reset"] in SAVED_RESETS]


def starter(defaults=None, name="New Mode"):
    """A first program for a new blocks mode: a bonus that grows with each scoring shot, its
    first lamp lit green while it runs, and a word in the log at 5 seconds left."""
    d = defaults or {}
    lamp = (d.get("lamps") or "").split()
    start = [{"op": "set", "var": "bonus", "value": {"k": "num", "v": 0}}]
    if lamp:
        start.append({"op": "jjp_lamp", "lamp": lamp[0], "color": "#00ff40", "blink": 0})
    return normalize({
        "vars": [{"name": "bonus", "reset": "mode"}],
        "scripts": [
            {"hat": {"kind": "mode_start"}, "do": start},
            {"hat": {"kind": "any_shot"}, "do": [
                {"op": "change", "var": "bonus", "by": {"k": "num", "v": 250000}},
                {"op": "score", "points": {"k": "var", "name": "bonus"}}]},
            {"hat": {"kind": "seconds_left", "seconds": 5}, "do": [
                {"op": "log", "text": "%s: 5 seconds left" % name}]},
        ]})


def load(path):
    with open(path, encoding="utf-8") as f:
        return normalize(json.load(f))


def save(path, program):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(MY.embed(normalize(program)), f, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def media_used(program):
    """PAD-2040: the files of its own its blocks play: (sound files, music beds), for the .mode's
    sound_files and music_files (the runtime makes only those)."""
    prog = flat(program)
    sounds, beds = [], []

    def stmt(b, _path):
        if b.get("op") == "sound" and FILE_RE.match(str(b.get("sound") or "")) and b["sound"] not in sounds:
            sounds.append(b["sound"])
        if b.get("op") == "music" and FILE_RE.match(str(b.get("bed") or "")) and b["bed"] not in beds:
            beds.append(b["bed"])
    for s in prog["scripts"]:
        _walk(s["do"], stmt, [])
    return sounds, beds


# ============================================================================ checks
def _walk(stmts, fn, path):
    for i, b in enumerate(stmts or []):
        if not isinstance(b, dict):
            continue
        fn(b, path + [i])
        if b.get("op") == "if":
            _walk(b.get("then"), fn, path + [i, "then"])
            _walk(b.get("else"), fn, path + [i, "else"])


def _values(x):
    """Every value and condition inside a statement, a value or a condition."""
    if isinstance(x, dict):
        if "k" in x:
            yield x
        for k, v in x.items():
            if k in ("then", "else"):
                continue
            yield from _values(v)
    elif isinstance(x, list):
        for v in x:
            yield from _values(v)


def _dicts(x):
    """Every dict inside *x*, an If's then and else too."""
    if isinstance(x, dict):
        yield x
        x = list(x.values())
    if isinstance(x, list):
        for v in x:
            yield from _dicts(v)


def combo_steps(hat):
    """A combo's steps, each a list of the switches that make it."""
    out = []
    for x in (hat.get("shots") if isinstance(hat.get("shots"), list) else [])[:COMBO_STEPS_MAX + 2]:
        alts = [str(a) for a in (x if isinstance(x, list) else [x]) if a]
        out.append(alts)
    return out


def _idle_hat(h):
    k = h.get("kind")
    return k in IDLE_HATS or (k in ("shot", "switch", "combo", "var_changed", "ball_saved", "drop_hit") and h.get("when") in ("idle", "any"))


_SB = []


def sb():
    """Spike 2's blocks module (its ready-made light shows and their checks), loaded once and only when asked for."""
    if not _SB:
        import importlib
        import sys
        if "pinball_decryptor" not in sys.modules:       # loaded by its path (tools/pb_modes/pbblocks.py)
            repo = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
            if repo not in sys.path:
                sys.path.append(repo)
        _SB.append(importlib.import_module("pinball_decryptor.plugins.stern.block_modes"))
    return _SB[0]


def show_key(b):
    """What a Light show block's table goes by, so the same ready-made or own-named show makes one (None: its own)."""
    if b.get("show") in sb().SHOWS:
        return "k:" + b["show"]
    return "m:" + str(b.get("name") or "").strip().lower() if b.get("show") == "mine" else None


def show_table(b, prog):
    """A Light show block's (repeat, steps); no steps: it runs nothing."""
    S = sb()
    return max(0, min(S.REPEAT_MAX, int(S.show_repeat(b, prog)))), S.show_steps(b, prog)


def fx_row(st):
    """One step of a drawn show as its numbers: pattern, ms, colour, second colour, x, y, rate, GI, blend."""
    S = sb()
    px, py = (S.PLACES.get(st.get("at", "center")) or S.PLACES["center"])[1:]
    if st.get("at") == "xy":
        px, py = _int(st.get("x"), px), _int(st.get("y"), py)
    return (FX_ORDER.index(st["fx"]), max(S.STEP_MS_MIN, min(S.STEP_MS_MAX, _int(st.get("ms"), 500))),
            _rgb(st.get("a")), _rgb(st.get("b")), px, py, max(0, min(S.FX_RATE_MAX, _int(st.get("rate"), 0))),
            GI_ORDER.index(st.get("gi")) if st.get("gi") in GI_ORDER else 0,
            max(0, min(S.STEP_MS_MAX, _int(st.get("blend"), 0))))


def gauge_pips(b):
    return max(1, min(GAUGE_MAX, _int(b.get("count"), GAUGE_PIPS)))


def catalogue(port):
    """{hats, ops, values, conds}: the blocks this title's palette offers (PAD-2369), as PB's and Spooky's do."""
    port = port or {}
    out = {"hats": list(HATS), "ops": list(OPS), "values": list(VALUES), "conds": list(CONDS)}
    st, pl = port.get("stock") or {}, port.get("played") or {}

    def drop(group, *blocks):
        out[group] = [b for b in out[group] if b not in blocks]

    if not port.get("lamps"):
        drop("ops", "jjp_lamp", "jjp_lamp_fade", "jjp_lamp_off", "lights_off", "light_mode", "unlight_mode",
             "light_show", "light_show_off", "show")
        drop("conds", "lit", "lamp_fitted")
    if not port.get("game_shows"):
        drop("ops", "game_show")
    if not any(c.get("pulse") for c in port.get("coils") or ()):
        drop("ops", "jjp_coil")
    if not DR.drops(port):                              # PAD-2691
        drop("ops", "drop")
        drop("hats", "drop_hit")                        # PAD-2789
        drop("conds", "drops")                          # PAD-2748
    played = st.get("objects") or pl.get("names") or port.get("proc_modes")
    if not played:
        drop("hats", "played")
        drop("conds", "played")
        drop("values", "all_played")
    if not played or port.get("engine") == "proc":      # P-ROC (Wizard of Oz): no Mode class start to hold off
        drop("hats", "game_mode")
        drop("ops", "place_pass")
    return out


def problems(program, names=None, marks=None):
    """What stops the program making C++ that does what it says (empty: none).  *names*: the
    title's {switches, lamps, sound, coil_pulse} lists, to check its picks against (and its
    own ``files``, when known).  *marks*, a list, is given ``[{"text", "paths"}]``: the rows each
    line is about (PAD-2223, core/row_marks.py)."""
    return MY.problems(normalize(program), lambda p, m: _problems(p, names, m), marks)


def _problems(program, names, marks):
    """:func:`problems` of a program with no block of the user's own left in it."""
    prog = normalize(program)
    names = names or {}
    out = []
    var_names = {v["name"] for v in prog["vars"]}
    timer_names = [t["name"].lower() for t in prog.get("timers") or []]
    menu_names = [m["name"].lower() for m in prog.get("menus") or []]
    combo_names = {str(s["hat"].get("name") or "").strip().lower() for s in prog["scripts"] if s["hat"]["kind"] == "combo"}
    known = {k: set(names.get(k) or ()) for k in ("switches", "lamps", "sound", "coil_pulse")}
    drop_names = DR.known(names.get("drops"))
    files = set(names["files"]) if names.get("files") is not None else None
    if not prog["scripts"]:
        out.append("No scripts yet: start with a When block.")
    out += [BV.problem(v) for v in prog["vars"] if BV.problem(v)]                # PAD-2266
    if prog.get("shows"):                                                        # PAD-2036/2369
        sb()._check_shows(prog, {"out": out, "program": prog})
    if len(timer_names) > MAX_TIMERS:
        out.append("A mode has up to %d timers." % MAX_TIMERS)
    for t in timer_names:
        if not t:
            out.append("A timer has no name.")
        elif timer_names.count(t) > 1:
            out.append("Two timers are called %s." % t)
    if len(menu_names) > MENUS_MAX:
        out.append("A mode has up to %d menus." % MENUS_MAX)
    for m in prog.get("menus") or []:
        what = "Menu %s" % (m["name"] or "(no name)")
        if not m["name"]:
            out.append("A menu has no name.")
        elif menu_names.count(m["name"].lower()) > 1:
            out.append("Two menus are called %s." % m["name"])
        if not m["title"]:
            out.append("%s has no title." % what)
        if len(m["items"]) < 2 or len(m["items"]) > MENU_ITEMS_MAX:
            out.append("%s needs 2 to %d choices." % (what, MENU_ITEMS_MAX))
        if any(not i for i in m["items"]):
            out.append("%s has an empty choice." % what)
    if len(combo_names) > COMBOS_MAX:
        out.append("A mode has up to %d combos." % COMBOS_MAX)

    def name_ok(kind, v, what):
        if not v:
            out.append("%s: no %s picked" % (what, kind_word(kind)))
        elif known.get(kind) and v not in known[kind]:
            out.append("%s: %s is not on this game" % (what, v))

    def file_ok(v, what, kind):
        if not v:
            out.append("%s: no %s picked" % (what, kind))
        elif not FILE_RE.match(v):
            out.append("%s: %s is not a file name" % (what, v))
        elif files is not None and v not in files:
            out.append("%s: there is no %s in the mode folder" % (what, v))

    def named(v, have, what, kind):
        if not str(v or "").strip():
            out.append("%s: no %s picked" % (what, kind))
        elif str(v).strip().lower() not in have:
            out.append("%s: this mode has no %s called %s" % (what, kind, v))

    at = {}                                  # PAD-2223: index in out -> the row it is about
    for si, s in enumerate(prog["scripts"]):
        n0 = len(out)
        h = s["hat"]
        where = "Script %d (%s)" % (si + 1, hat_words(h))
        if h["kind"] == "shot":
            name_ok("switches", h.get("shot"), where)
        if h["kind"] == "drop_hit":                     # PAD-2789
            bad = DR.hat_problem(h, where, drop_names)
            if bad:
                out.append(bad)
        if h["kind"] in ("shot", "switch", "combo", "var_changed", "ball_saved", "drop_hit") and h.get("when", "running") not in WHEN:
            out.append("%s: it says neither while it runs nor while it is not running" % where)
        if h["kind"] in ("every", "seconds_left") and not _pos_num(h.get("seconds")):
            out.append("%s: the seconds must be a number above 0" % where)
        if h["kind"] == "played" and not str(h.get("mode") or "").strip():
            out.append("%s: no game mode picked" % where)
        if h["kind"] == "game_mode" and not place_name(h) and not str(h.get("mode", "")).strip():
            out.append("%s: none of the game's modes is picked." % where)
        if h["kind"] == "timer_done":
            named(h.get("timer"), timer_names, where, "timer")
        if h["kind"] == "var_changed":                  # PAD-2234
            if not str(h.get("var") or "").strip():
                out.append("%s: no variable picked" % where)
            elif h.get("var") not in var_names:
                out.append("%s: this mode has no variable called %s" % (where, h.get("var")))
            if h.get("test", "any") not in ("any", "is"):
                out.append("%s: it says neither changes nor becomes" % where)
            elif h.get("test") == "is" and _int(h.get("value"), None) is None:
                out.append("%s: it needs a whole number to become" % where)
        if h["kind"] == "menu_pick":
            named(h.get("menu"), menu_names, where, "menu")
        if h["kind"] == "combo":
            steps = combo_steps(h)
            if len(steps) < 2 or len(steps) > COMBO_STEPS_MAX:
                out.append("%s: a combo has 2 to %d shots" % (where, COMBO_STEPS_MAX))
            for alts in steps:
                if not alts:
                    out.append("%s: a combo step has no switch" % where)
                for a in alts:
                    name_ok("switches", a, where)
            if not _pos_num(h.get("seconds")):
                out.append("%s: the seconds must be a number above 0" % where)
        idle = _idle_hat(h)
        RM.mark(at, out, n0, ["scripts", si, "hat"])
        cur = []                             # (where its lines start, its path) of the block checked last

        def stmt(b, _path, where=where, idle=idle, cur=cur, si=si):
            if cur:
                RM.mark(at, out, *cur.pop())
            cur.append((len(out), ["scripts", si, "do"] + _path))
            op = b.get("op")
            if op not in OPS:
                out.append("%s: a block this game cannot run (%s)" % (where, op))
                return
            if op in ("start_mode", "end_mode") and b.get("mode"):              # PAD-2240: another of your modes
                mode = b.get("mode")
                if not isinstance(mode, str) or not MODE_FILE_RE.match(mode):
                    out.append("%s: %s a mode that is not one" % (where, "starts" if op == "start_mode" else "ends"))
                elif names.get("modes") is not None and mode not in names["modes"]:
                    out.append("%s: %s a mode that is not in this project (%s): pick it again"
                               % (where, "starts" if op == "start_mode" else "ends", mode))
            elif op == "start_mode" and not idle:
                out.append("%s: Start the mode works only in a script that runs while it is not running"
                           " (it is already running here)" % where)
            if op in ("set", "change") and b.get("var") not in var_names:
                out.append("%s: %s names no variable of this mode" % (where, stmt_words(b)))
            if op == "change" and BC.problem(b, where):                              # PAD-2235
                out.append(BC.problem(b, where))
            if op == "jjp_sound":
                name_ok("sound", b.get("sound"), where)
            if op in ("jjp_lamp", "jjp_lamp_off", "jjp_lamp_fade", "light_mode"):
                name_ok("lamps", b.get("lamp"), where)
            if op in ("light_mode", "set_hits"):
                name_ok("switches", b.get("shot"), where)
            if op == "ball_save" and BS.is_full(b):                                 # PAD-2743
                out.extend("%s: a block %s" % (where, p.rstrip("."))
                           for p in BS.problems(b, names.get("ball_save_opts", BS.OPTIONS)))
                light = b.get("insert")
                if isinstance(light, str) and light.strip() not in ("", "none"):
                    name_ok("lamps", light.strip(), where)
            if op == "jjp_coil":
                name_ok("coil_pulse", b.get("coil"), where)
            if op == "drop":                                                        # PAD-2691
                bad = DR.problem(b, where, drop_names)
                if bad:
                    out.append(bad)
            if op in ("timer_start", "timer_stop"):
                named(b.get("timer"), timer_names, where, "timer")
            if op in ("menu_open", "menu_close"):
                named(b.get("menu"), menu_names, where, "menu")
            if op == "light_show":
                pat = str(b.get("lamps") or "")
                if not pat:
                    out.append("%s: no lamps picked for the light show" % where)
                elif "%" in pat and not (0 <= _int(b.get("first"), -1) <= _int(b.get("last"), -1)):
                    out.append("%s: the light show's first lamp comes after its last" % where)
            if op == "show":                                                        # PAD-2369
                sb()._check_show(b, where, {"out": out, "program": prog})
            if op == "game_show" and names.get("kit") == "jjp" and str(b.get("name") or "") not in {
                    s["name"] for s in names.get("game_shows") or ()}:
                out.append("%s: this game has no light show of its own called %s" % (where, b.get("name") or "(none)"))
            if op == "hud_gauge" and not 1 <= _int(b.get("count"), GAUGE_PIPS) <= GAUGE_MAX:
                out.append("%s: a gauge has 1 to %d pips" % (where, GAUGE_MAX))
            if op == "online_add":
                from_sb = sb().online_count_problem(b.get("count"))
                if from_sb:
                    out.append("%s adds to an online count: %s" % (where, from_sb))
            if op == "sound":
                file_ok(b.get("sound"), where, "sound file")
            if op == "music" and b.get("bed"):
                file_ok(b.get("bed"), where, "music file")
            if op == "clip" and b.get("clip"):
                file_ok(b.get("clip"), where, "clip")
            if op == "if" and not b.get("cond"):
                out.append("%s: an If with an empty condition" % where)
            slots = {"score": "points", "add_time": "seconds", "set_time": "seconds", "set": "value", "change": "by",
                     "set_hits": "value", "score_weapon": "points", "timer_start": "ms", "hud_counter": "value",
                     "hud_gauge": "value", "hud_progress": "value", "online_add": "by"}
            if op in slots and not isinstance(b.get(slots[op]), dict):
                out.append("%s: %s has an empty slot" % (where, stmt_words(b)))
            if op == "log" and b.get("what") == "data" and not isinstance(b.get("value"), dict):      # PAD-2413
                out.append("%s: it writes data in the log, but no data is picked" % where)
            for v in _values({k: v for k, v in b.items() if k not in ("then", "else")}):
                if v.get("k") == "var" and v.get("name") not in var_names:
                    out.append("%s: a value names the variable %r, which this mode does not have" % (where, v.get("name")))
                if v.get("k") == "hits":
                    name_ok("switches", v.get("shot"), where)
                if v.get("k") == "lamp_fitted":
                    name_ok("lamps", v.get("lamp"), where)
                if v.get("k") == "drops":                            # PAD-2748
                    bad = DR.cond_problem(v, where, drop_names)
                    if bad:
                        out.append(bad)
                if v.get("k") == "timer_left":
                    named(v.get("timer"), timer_names, where, "timer")
                if v.get("k") == "menu_pick":
                    named(v.get("menu"), menu_names, where, "menu")
                if v.get("k") == "combo_steps":
                    named(v.get("combo"), combo_names, where, "combo")
                if v.get("k") == "setting" and not str(v.get("key") or "").strip():
                    out.append("%s: a setting value has no setting picked" % where)
                if v.get("k") == "played" and not str(v.get("mode") or "").strip():
                    out.append("%s: a played condition has no game mode picked" % where)
                if v.get("k") in ("op", "cmp", "and", "or") and (not isinstance(v.get("a"), dict) or not isinstance(v.get("b"), dict)):
                    out.append("%s: a sum or a comparison has an empty slot" % where)
                if v.get("k") == "not" and not isinstance(v.get("a"), dict):
                    out.append("%s: a Not has an empty slot" % where)
        _walk(s["do"], stmt, [])
        if cur:
            RM.mark(at, out, *cur.pop())
    out += place_problems(prog)
    if marks is not None:
        marks.extend(RM.marks_of(out, at))
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def kind_word(kind):
    return {"switches": "switch", "lamps": "lamp", "sound": "sound", "coil_pulse": "coil"}.get(kind, kind)


def _pos_num(v):
    try:
        return float(v) > 0
    except (TypeError, ValueError):
        return False


def _while(h):
    return {"idle": " while it is not running", "any": ""}.get(h.get("when"), " while it runs")


def hat_words(h):
    k = h.get("kind")
    return {"mode_start": "when the mode starts", "mode_end": "when the mode ends",
            "shot": "when %s is hit%s" % (h.get("shot") or "a switch",
                                          " while it is not running" if h.get("when") == "idle" else
                                          " at any time" if h.get("when") == "any" else ""),
            "any_shot": "when a scoring shot is made", "every": "every %s s" % h.get("seconds"),
            "seconds_left": "at %s s left" % h.get("seconds"),
            "played": "when the game %s %s" % ("ends" if h.get("when") == "ended" else "starts", h.get("mode") or "a mode"),
            "switch": "when any switch is hit%s" % _while(h),
            "ball_end": "when the ball ends", "drain": "when a ball drains",
            "ball_saved": "when a ball is saved%s" % _while(h),                               # PAD-2743
            "drop_hit": "when %s is hit%s" % (DR.hat_words(h), _while(h)),                    # PAD-2789
            "timer_done": "when timer %s runs out" % (h.get("timer") or "?"),
            "combo": "when combo %s is made%s" % (h.get("name") or "?", _while(h)),
            "menu_pick": "when a choice is picked from menu %s" % (h.get("menu") or "?"),
            "video_done": "when its video mode is over",
            "game_mode": "when the game starts its %s (in its place)" % (place_name(h) or "(no mode)"),
            "var_changed": "when %s %s%s" % (h.get("var") or "a variable",                 # PAD-2234
                                             "becomes %s" % h.get("value") if h.get("test") == "is" else "changes",
                                             _while(h))}.get(k, k)


def stmt_words(b):
    return {"set": "Set a variable", "change": "Change a variable", "score": "Score", "add_time": "Add seconds",
            "set_time": "Set the clock", "set_hits": "Set a switch's hits", "score_weapon": "Score with the weapon",
            "timer_start": "Start a timer", "hud_counter": "Show a counter",
            "hud_gauge": "Fill the gauge", "hud_progress": "Show on the panel", "online_add": "Add to an online count",
            "place_pass": "Let the game's mode run"}.get(b.get("op"), b.get("op"))


def _ops(lst):
    """Every statement's op in *lst*, inside Ifs too."""
    out = []
    for b in lst or []:
        out.append((b or {}).get("op"))
        out += _ops((b or {}).get("then")) + _ops((b or {}).get("else"))
    return out


def place_problems(prog):
    """PAD-2038/2042: Spike 2's checks of a mode in the place of one of the game's own (PAD-710/2005)."""
    out = []
    walk = lambda s: _ops(s.get("do") or [])          # noqa: E731
    places_ = any(s["hat"].get("kind") == "game_mode" for s in prog["scripts"])
    if any(s["hat"].get("kind") == "game_mode" and not any(op in ("start_mode", "place_pass") for op in walk(s))
           for s in prog["scripts"]):
        out.append("A When the game starts one of its modes script with no Start the mode in it starts nothing, and "
                   "the game's mode does not run either. Add Let the game's mode run to play the game's own mode "
                   "instead.")
    if not places_ and any("place_pass" in walk(s) for s in prog["scripts"]):
        out.append("Let the game's mode run does nothing here. It only works in a mode with a When the game starts "
                   "one of its modes script.")
    return out


def place_name(h):
    """A game-mode hat's mode (PAD-2042): its name, as the editor saved it."""
    return str((h or {}).get("name") or "").strip()


# ============================================================================ C++
#: PAD-2240: a Start or End the mode block's other mode: its .mode file's name without ".mode"
MODE_FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,58}$")


def _str(s):
    """A C string literal of *s* (printable ASCII only)."""
    s = "".join(c for c in str(s or "") if 32 <= ord(c) < 127)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _ident(name, i):
    base = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()[:24] or "v"
    return "v%d_%s" % (i, base)


HELPERS = {
    # a text line of the stage, placed and coloured (percent of the screen)
    "line": """__attribute__((unused)) static void jb_line(int line, const char *t, float x, float y, float w, float h, unsigned rgb)
{
    jm_text_at(line, x, y, w, h);
    jm_text_look(line, "", rgb);
    jm_text(line, t);
}
__attribute__((unused)) static const char *jb_num(long long v)
{
    static char b[4][32];
    static int k;
    char *o = b[k++ & 3], t[24];
    snprintf(t, sizeof t, "%lld", v < 0 ? -v : v);
    int n = (int)strlen(t), j = 0;
    if (v < 0) o[j++] = '-';
    for (int i = 0; i < n; i++) {
        if (i && (n - i) % 3 == 0) o[j++] = ',';
        o[j++] = t[i];
    }
    o[j] = 0;
    return o;
}
__attribute__((unused)) static void jb_say(int line, const char *text, long long v, int has, float x, float y, float w, float h, unsigned rgb)
{
    char b[96];
    if (has) snprintf(b, sizeof b, "%s%s%s", text, *text ? " " : "", jb_num(v));
    else snprintf(b, sizeof b, "%s", text);
    jb_line(line, b, x, y, w, h, rgb);
}""",
    "award": """static long jb_award_until;
__attribute__((unused)) static void jb_award(const char *text, long long v, int has, const char *sub, int ms)
{
    jb_say(%d, text, v, has, 10, 30, 80, 18, 0xffd000);
    jb_line(%d, sub, 15, 50, 70, 7, 0xffffff);
    jb_award_until = jm_now() + ms;
}""" % (LINE_AWARD, LINE_AWARD_SUB),
    "light": """static bool jb_lit, jb_lit_on;
static const char *jb_lit_shot = "", *jb_lit_lamp = "";
static unsigned jb_lit_rgb;
static int jb_lit_blink;
__attribute__((unused)) static void jb_light(const char *shot, const char *lamp, unsigned rgb, int blink)
{
    if (jm_running()) { jm_log("Light the mode: it is running already"); return; }
    jb_lit = true; jb_lit_shot = shot; jb_lit_lamp = lamp; jb_lit_rgb = rgb; jb_lit_blink = blink;
    jb_lit_on = jm_lamp(lamp, rgb, blink) != 0;
    jm_log("lit to start at %s (%s)", shot, lamp);
}
__attribute__((unused)) static void jb_unlight(void)
{
    if (jb_lit && jb_lit_on && !jm_running()) jm_lamp_off(jb_lit_lamp);
    jb_lit = jb_lit_on = false;
}""",
}


class _Gen:
    def __init__(self, prog, port=None):
        self.prog, self.port = prog, port
        self.var = {v["name"]: _ident(v["name"], i) for i, v in enumerate(prog["vars"])}
        self.timers = {t["name"].lower(): i for i, t in enumerate(prog.get("timers") or []) if t["name"]}
        self.menus = {m["name"].lower(): i for i, m in enumerate(prog.get("menus") or []) if m["name"]}
        self.combos = [s["hat"] for s in prog["scripts"] if s["hat"]["kind"] == "combo"][:COMBOS_MAX]
        self.combo_at = {}
        for k, h in enumerate(self.combos):
            self.combo_at.setdefault(str(h.get("name") or "").strip().lower(), k)
        self.hoff, self.lamps = [], []
        self.fx, self.fx_at = [], {}                    # PAD-2369: the drawn shows' tables
        self.used = set()

        def scan(b, _path):
            if b.get("op") == "set_hits" and b.get("shot") and b["shot"] not in self.hoff:
                self.hoff.append(b["shot"])
            if b.get("op") in ("jjp_lamp", "jjp_lamp_fade", "light_mode") and b.get("lamp") and b["lamp"] not in self.lamps:
                self.lamps.append(b["lamp"])
        for s in prog["scripts"]:
            _walk(s["do"], scan, [])

    def timer(self, name):
        return self.timers.get(str(name or "").strip().lower())

    def show(self, b):
        """A Light show block's drawn show -> its table's number (-1: it has no steps)."""
        key = show_key(b) or "b:%d" % id(b)
        if key not in self.fx_at:
            repeat, steps = show_table(b, self.prog)
            if not steps:
                return -1
            self.fx.append((repeat, [fx_row(st) for st in steps]))
            self.fx_at[key] = len(self.fx) - 1
        return self.fx_at[key]

    def menu(self, name):
        return self.menus.get(str(name or "").strip().lower())

    def val(self, v):
        if not isinstance(v, dict):
            return "0LL"
        k = v.get("k")
        if k == "num":
            try:
                n = float(str(v.get("v")).replace(",", ""))
            except ValueError:
                return "0LL"
            return "%dLL" % int(n) if n == int(n) else repr(n)
        if k == "var":
            return self.var.get(v.get("name"), "0LL")
        if k == "hits":
            if v.get("shot") in self.hoff:                 # PAD-2040: Set a switch's hits moved it
                return "((long long)jm_switch_hits(%s) + jb_hoff[%d])" % (_str(v.get("shot")), self.hoff.index(v["shot"]))
            return "(long long)jm_switch_hits(%s)" % _str(v.get("shot"))
        if k == "scored":
            return "(long long)jm_hits()"
        if k == "total":
            return "jm_total()"
        if k == "secs_left":
            return "(long long)jm_seconds_left()"
        if k == "all_played":
            return "(long long)jm_all_played()"
        if k == "balls":                                # PAD-2010
            return "(long long)jm_balls()"
        if k == "player":                               # PAD-2040
            return "(long long)jm_player()"
        if k == "timer_left":
            i = self.timer(v.get("timer"))
            return "jb_tleft(%d)" % i if i is not None else "0LL"
        if k == "combo_chain":
            return "(long long)jb_chain" if self.combos else "0LL"
        if k == "combo_steps":
            i = self.combo_at.get(str(v.get("combo") or "").strip().lower())
            return "(long long)jb_cstep[%d]" % i if i is not None else "0LL"
        if k == "menu_pick":
            i = self.menu(v.get("menu"))
            return "(long long)jb_mgot[%d]" % i if i is not None else "0LL"
        if k == "video_result":
            return VIDEO_RESULTS.get(v.get("what"), "0LL")
        if k == "weapon_mult":
            return "(long long)(jm_weapon_mult() + 0.5f)"
        if k == "setting":
            return "jm_setting(%s)" % _str(v.get("key"))
        if k == "op":
            a, b, op = self.val(v.get("a")), self.val(v.get("b")), ARITH.get(v.get("op"), "+")
            if op == "/":
                return "jb_div(%s, %s)" % (a, b)
            if op in ("<<", ">>"):          # PAD-2267
                return "%s(%s, %s)" % ("jb_shl" if op == "<<" else "jb_shr", a, b)
            return "(%s %s %s)" % (a, op, b)
        return "0LL"

    def cond(self, c):
        if not isinstance(c, dict):
            return "false"
        k = c.get("k")
        if k == "cmp":
            return "(%s %s %s)" % (self.val(c.get("a")), CMPS.get(c.get("op"), ">="), self.val(c.get("b")))
        if k == "and":
            return "(%s && %s)" % (self.cond(c.get("a")), self.cond(c.get("b")))
        if k == "or":
            return "(%s || %s)" % (self.cond(c.get("a")), self.cond(c.get("b")))
        if k == "not":
            return "!%s" % self.cond(c.get("a"))
        if k == "running":
            return "(jm_running() != 0)"
        if k == "can_start":                            # PAD-2040
            return "(jm_can_start() != 0)"
        if k == "lit":
            self.used.add("light")
            return "jb_lit"
        if k == "stock":
            self.used.add("stock")
            return "(jb_stock > 0)"
        if k == "played":
            return "(jm_played(%s) != 0)" % _str(c.get("mode"))
        if k == "lamp_fitted":
            return "(jm_lamp_fitted(%s) != 0)" % _str(c.get("lamp"))
        if k == "video_playing":
            return "(jm_video_playing() != 0)"
        if k == "ball_save_on":                         # PAD-2743: a mode's or the game's own
            return "(jm_ball_save_on() != 0)"
        if k == "drops" and c.get("state") in DR.STATES:         # PAD-2748
            sw = DR.state_switches(self.port, c)
            return "(jm_drop_state(%s) == JM_DROP_%s)" % (_str(" ".join(s for s, _down in sw)),
                                                          c["state"].upper()) if sw else "false"
        return "false"

    #: PAD-2392: a watched build's block numbers, by id(block); None in everything a machine gets
    ids = None

    def at(self, b, ind):
        return [] if self.ids is None else ["    " * ind + "jb_at(%d);" % self.ids[id(b)]]

    def stmts(self, lst, ind):
        out = []
        for b in lst or []:
            out.extend(self.at(b, ind) + self.stmt(b, ind))
        return out

    def script(self, s, ind):
        """A script's blocks where its hat's moment is."""
        return self.at(s["hat"], ind) + self.stmts(s["do"], ind)

    def _say(self, b, line, place, rgb=0xFFFFFF):
        value = b.get("value")
        self.used.add("line")
        return "jb_say(%d, %s, %s, %d, %s, 0x%06x);" % (
            line, _str(str(b.get("text") or "")[:TEXT_MAX]), self.val(value) if isinstance(value, dict) else "0LL",
            1 if isinstance(value, dict) else 0, place, rgb)

    def stmt(self, b, ind):
        t = "    " * ind
        op = (b or {}).get("op")
        if op in ("start_mode", "end_mode") and isinstance(b.get("mode"), str) and MODE_FILE_RE.match(b["mode"]):
            return [t + "jm_%s_mode(%s);   /* PAD-2240: another of your modes */"
                    % ("start" if op == "start_mode" else "end", _str(b["mode"]))]
        if op == "start_mode":
            return [t + "jm_start();"]
        if op == "place_pass":
            return [t + "jm_place_pass();"]
        if op == "end_mode":
            return [t + "jm_end();"]
        if op == "add_time":
            return [t + "jm_add_seconds((int)(%s));" % self.val(b.get("seconds"))]
        if op == "set_time":
            s = self.val(b.get("seconds"))
            if b.get("at_least"):
                return [t + "if (jm_seconds_left() < (int)(%s)) jm_set_seconds((int)(%s));" % (s, s)]
            return [t + "jm_set_seconds((int)(%s));" % s]
        if op == "multiball":
            return [t + "jm_multiball(%d, %d);" % (_int(b.get("balls"), 2), _int(b.get("save"), 10))]
        if op == "ball_save" and BS.is_full(b):         # PAD-2743: its light, grace, launch and limit too
            f = BS.filled(b)
            return [t + "{ static const struct jm_ball_saver bs_ = { %d, %d, %d, %d, %d, %d, %s, 0 }; jm_ball_saver(&bs_); }"
                    % (f["seconds"], f["grace_ms"], f["flash_ms"], f["max_saves"], f["launch"] == "manual",
                       f["again"] == "keep", _str(f["insert"]))]
        if op == "ball_save_stop":
            return [t + "jm_ball_saver_stop();"]
        if op == "ball_save":
            return [t + "jm_ball_save(%d);" % _int(b.get("seconds"), 10)]
        if op == "score":
            return [t + "jm_score(%s);" % self.val(b.get("points"))]
        if op == "set" and b.get("var") in self.var:
            return [t + "%s = %s;" % (self.var[b["var"]], self.val(b.get("value")))]
        if op == "change" and b.get("var") in self.var and BC.as_set(b) is not None:   # PAD-2235: - * / as a Set
            return [t + "%s = %s;" % (self.var[b["var"]], self.val(BC.as_set(b)))]
        if op == "change" and b.get("var") in self.var:
            return [t + "%s += %s;" % (self.var[b["var"]], self.val(b.get("by")))]
        if op == "if":
            lines = [t + "if (%s) {" % self.cond(b.get("cond"))] + self.stmts(b.get("then"), ind + 1)
            if b.get("else") is not None:
                lines += [t + "} else {"] + self.stmts(b.get("else"), ind + 1)
            return lines + [t + "}"]
        if op == "jjp_sound":
            return [t + "jm_sound(%s);" % _str(b.get("sound"))]
        if op == "jjp_lamp":
            return [t + "jm_lamp(%s, 0x%06x, %d);" % (_str(b.get("lamp")), _rgb(b.get("color")), _int(b.get("blink"), 0))]
        if op == "jjp_lamp_off":
            return [t + "jm_lamp_off(%s);" % _str(b.get("lamp"))]
        if op == "jjp_title" or (op == "hud_text" and b.get("which") == "title"):
            if isinstance(b.get("value"), dict):
                return [t + "{ static char jb_t[64]; snprintf(jb_t, sizeof jb_t, \"%%s %%lld\", %s, (long long)(%s)); jm_title(jb_t); }"
                        % (_str(b.get("text")), self.val(b.get("value")))]
            return [t + "jm_title(%s);" % _str(b.get("text"))]
        if op == "show":                                 # PAD-2369
            k = self.show(b)
            return [t + "jm_show(jb_fx%d, %d, %d);" % (k, len(self.fx[k][1]), self.fx[k][0])] if k >= 0 else []
        if op == "game_show":
            return [t + "jm_game_show(%s);" % _str(b.get("name"))]
        if op == "hud_gauge":
            return [t + "jm_gauge(%s, %d, 0x%06x);" % (self.val(b.get("value")), gauge_pips(b),
                                                      _rgb(b.get("color") or GAUGE_COLOR))]
        if op == "hud_progress":
            return [t + "jm_progress(%s);" % self.val(b.get("value"))]
        if op == "online_add":
            return [t + "jm_online_add(%s, (long)(%s));" % (_str(b.get("count")), self.val(b.get("by")))]
        if op == "jjp_coil":
            return [t + "jm_coil(%s, %d);" % (_str(b.get("coil")), _int(b.get("ms"), 0))]
        if op == "drop":                                 # PAD-2691: one call a coil; the runtime spaces them out
            up, units = DR.moves(self.port, b.get("what"), b.get("to")) or (0, ())
            return ["%sjm_drop(%d, %s, %s);" % (t, up, _str(coil), _str(" ".join(sw))) for coil, sw, _down in units] or [
                t + "// drop targets this game has not got"]
        if op == "log" and b.get("what") == "data":      # PAD-2413: "shots = 4", "the mode is lit = yes"
            v, called = b.get("value"), _str(BWD.log_name(b))
            if isinstance(v, dict) and v.get("k") in CONDS:
                return [t + 'jm_log("%%s = %%s", %s, (%s) ? "yes" : "no");' % (called, self.cond(v))]
            return [t + 'jm_log("%%s = %%lld", %s, (long long)(%s));' % (called, self.val(v))]
        if op == "log":
            return [t + "jm_log(\"%%s\", %s);" % _str(b.get("text"))]
        # ---- PAD-2040: Spike 2's catalogue on JJP
        if op == "light_mode":
            self.used.add("light")
            return [t + "jb_light(%s, %s, 0x%06x, %d);" % (_str(b.get("shot")), _str(b.get("lamp")),
                                                            _rgb(b.get("color") or "#ffd000"), _int(b.get("blink"), 2))]
        if op == "unlight_mode":
            self.used.add("light")
            return [t + "jb_unlight();"]
        if op == "lights_off":
            lines = [t + "jm_lamp_off(%s);" % _str(n) for n in self.lamps]
            for s in range(STRIPS):
                if any(x.get("op") == "light_show" and _int(x.get("strip"), 0) == s for x in self._all_stmts()):
                    lines.append(t + "jm_strip_off(%d);" % s)
            return lines or [t + "/* lights_off: it lights no lamps */"]
        if op == "jjp_lamp_fade":
            return [t + "jm_lamp_fade(%s, 0x%06x, %d);" % (_str(b.get("lamp")), _rgb(b.get("color")), max(0, _int(b.get("ms"), 500)))]
        if op == "light_show":
            s = max(0, min(STRIPS - 1, _int(b.get("strip"), 0)))
            return [t + "if (jm_strip(%d, %s, %d, %d)) jm_strip_fx(%d, %d, 0x%06x, 0x%06x, %d, %d);" % (
                s, _str(b.get("lamps")), _int(b.get("first"), 0), _int(b.get("last"), 0), s,
                FX.get(b.get("fx"), 2), _rgb(b.get("color")), _rgb(b.get("color2") or "#000000"),
                max(50, _int(b.get("ms"), 1000)), max(1, _int(b.get("size"), 3)))]
        if op == "light_show_off":
            return [t + "jm_strip_off(%d);" % max(0, min(STRIPS - 1, _int(b.get("strip"), 0)))]
        if op == "flippers":
            return [t + "jm_flippers(%d);" % (0 if b.get("to") == "off" else 1)]
        if op == "hold_ball":
            return [t + "jm_hold_ball(%d);" % (0 if b.get("to") == "off" else 1)]
        if op == "set_hits" and b.get("shot") in self.hoff:
            i = self.hoff.index(b["shot"])
            return [t + "jb_hoff[%d] = (%s) - (long long)jm_switch_hits(%s);" % (i, self.val(b.get("value")), _str(b["shot"]))]
        if op == "score_weapon":
            return [t + "jm_score_weapon(%s);" % self.val(b.get("points"))]
        if op in ("timer_start", "timer_stop"):
            i = self.timer(b.get("timer"))
            if i is None:
                return [t + "/* %s: no such timer */" % op]
            if op == "timer_stop":
                return [t + "jb_t[%d] = 0;" % i]
            return [t + "{ long long jb_ms = %s; jb_t[%d] = jm_now() + (long)(jb_ms > 0 ? jb_ms : 1); }" % (self.val(b.get("ms")), i)]
        if op in ("menu_open", "menu_close"):
            i = self.menu(b.get("menu"))
            return [t + ("jb_%s(%d);" % (op, i) if i is not None else "/* %s: no such menu */" % op)]
        if op == "words":
            if not b.get("text") and not isinstance(b.get("value"), dict):
                return [t + "jm_text(%d, \"\");" % LINE_WORDS]
            return [t + self._say(b, LINE_WORDS, "5, 38, 90, 16", _rgb(b.get("color") or "#ffffff"))]
        if op == "hud_text":
            return [t + self._say(b, LINE_HUD, "5, 86, 90, 6")]
        if op == "hud_counter":
            k = max(1, min(3, _int(b.get("counter"), 1)))
            self.used.add("line")
            return [t + "jb_say(%d, %s, %s, 1, 62, %d, 34, 6, 0xffffff);" % (
                LINE_COUNTER + k - 1, _str(str(b.get("label") or "")[:24]), self.val(b.get("value")), 4 + 7 * (k - 1))]
        if op == "hud_award":
            value = b.get("value")
            self.used.update(("line", "award"))
            return [t + "jb_award(%s, %s, %d, %s, %d);" % (
                _str(str(b.get("text") or "")[:TEXT_MAX]), self.val(value) if isinstance(value, dict) else "0LL",
                1 if isinstance(value, dict) else 0, _str(str(b.get("sub") or "")[:TEXT_MAX]),
                1000 * max(1, min(10, _int(b.get("seconds"), 2))))]
        if op == "panel":
            return [t + "jm_panel(%d);" % (0 if b.get("show") == "off" else 1)]
        if op == "game_sounds":
            return [t + "jm_game_sounds(%s);" % _str("none" if b.get("which") == "none" else "all")]
        if op == "music_duck":
            return [t + "jm_music_duck(%d);" % max(0, min(100, _int(b.get("keep"), 0)))]
        if op == "clip":
            name = str(b.get("clip") or "")
            where = b.get("where") if b.get("where") in ("full", "loop", "once") else "full"
            layer = LAYER_FULL if where == "full" else LAYER_BEHIND
            if not name:
                return [t + "jm_layer_off(%d);" % layer]
            if not FILE_RE.match(name):
                return [t + "/* clip: not a file name */"]
            return [t + "jm_layer(%d, %s, %s);" % (layer, _str(name), "JM_LOOP" if where == "loop" else "JM_ONCE")]
        if op == "sound":
            name = str(b.get("sound") or "")
            return [t + ("jm_sound(%s);" % _str(name) if FILE_RE.match(name) else "/* sound: no file */")]
        if op == "music":
            name = str(b.get("bed") or "")
            return [t + ("jm_music(%s);" % _str(name) if not name or FILE_RE.match(name) else "/* music: not a file */")]
        return [t + "/* %s: not on this game */" % re.sub(r"[^a-z_]", "", str(op))]

    def _all_stmts(self):
        out = []
        for s in self.prog["scripts"]:
            _walk(s["do"], lambda b, _p: out.append(b), [])
        return out


def _int(v, dflt):
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return dflt


def _rgb(c):
    m = re.match(r"^#?([0-9a-fA-F]{6})$", str(c or ""))
    return int(m.group(1), 16) if m else 0xffffff


def _when_test(h, run):
    w = h.get("when") if h.get("when") in WHEN else "running"
    return w == "any" or (w == "running") == run


_RESET_WORDS = {"mode": "each time it starts", "kept": "kept", "saved": "saved, each player's", "saved_all": "saved, everyone's"}


def watch_names(program):
    """PAD-2392: ``{"program", "paths", "vars", "timers"}`` of a watched build, as core.block_watch.Watch takes a
    mode: the names by the numbers :func:`to_cpp` gives them. And ``normalize``, what the program was read by."""
    raw, prog = normalize(program), flat(program)
    return {"normalize": normalize, "program": raw, "paths": [p for p, _b in BW.block_ids(prog)],
            "vars": [v["name"] for v in prog["vars"]], "timers": [t["name"] for t in prog.get("timers") or []]}


def _watch_helpers(prog, g, blocks, key):
    """PAD-2392: Try it's own lines: each block says it runs (jjpmodes.c keeps the numbers for the app), and waits
    there when the app asked for a stop."""
    timers = prog.get("timers") or []
    nv, nt = len(prog["vars"]), len(timers)
    return ["// Try it's build (PAD-2392): the app shows which block runs. What a machine gets has none of this.",
            'extern "C" void jm_blk_open(const char *key, int blocks, int vars, int timers);',
            'extern "C" int jm_blk_at(int id);',
            'extern "C" void jm_blk_say(const long long *vars, const long long *timers);',
            'extern "C" void jm_blk_hold(int id);',
            "static void jb_look()",
            "{",
            "    long long v[%d] = {%s};" % (max(1, nv), ", ".join(g.var[v["name"]] for v in prog["vars"]) or "0"),
            "    long long t[%d] = {%s};" % (max(1, nt), ", ".join("jb_t[%d] ? jb_tleft(%d) : -1LL" % (i, i)
                                                                   for i in range(nt)) or "-1LL"),
            "    jm_blk_open(%s, %d, %d, %d);" % (_str(key), blocks, nv, nt),
            "    jm_blk_say(v, t);",
            "}",
            "static __attribute__((unused)) void jb_at(int id)",
            "{",
            "    if (jm_blk_at(id) < 0) { jb_look(); jm_blk_at(id); }",
            "    if (jm_blk_at(-1)) { jb_look(); jm_blk_hold(id); }",
            "}"]


def to_cpp(program, name="", code="", watch=None, port=None):
    """The C++ a program makes (jjp_mode.h): one function per moment, its scripts in order. *watch*: Try it's name for
    a watched mode (PAD-2392); *port*: the game's, for the drop targets' coils and switches (PAD-2691)."""
    prog = flat(program)
    g = _Gen(prog, port)
    by = {}
    for i, s in enumerate(prog["scripts"]):
        by.setdefault(s["hat"]["kind"], []).append((i, s))
    # a first pass over every script fills g.used (the helpers it needs) before any line is written
    for s in prog["scripts"]:
        g.stmts(s["do"], 1)
    timers = prog.get("timers") or []
    menus = prog.get("menus") or []
    combos = g.combos
    light = "light" in g.used or "light" in _cond_kinds(prog)
    stock = "stock" in g.used
    watched = []                                        # PAD-2234: the variables a When it changes watches
    for _i, s in by.get("var_changed", []):
        v = s["hat"].get("var")
        if v in g.var and v not in watched:
            watched.append(v)

    L = ["// %s - made of blocks in the app's Modes tab (PAD-1384)." % (name or code or "A mode"),
         "// The app writes this file again from %s%s at every change: change the blocks, not this." % (code or "its", SUFFIX),
         "// Its settings (start, scoring shots, seconds, sounds, lamps, screen) are its .mode file.",
         '#include "jjp_mode.h"']
    if "line" in g.used or menus:
        L += ["#include <stdio.h>", "#include <string.h>"]
    L.append("")
    for v in prog["vars"]:
        L.append("static long long %s%s;   // %s (%s)" % (
            g.var[v["name"]], " = %d" % start_of(v) if start_of(v) else "", v["name"].replace("*/", ""),
            _RESET_WORDS.get(v["reset"], "kept")))
    saved = saved_vars(prog, code or name or "mode")
    if watched:                                         # PAD-2234: each as last seen; a starting value taken in
        L += ["static long long jb_vlast[%d];   // PAD-2234: %s as last seen" % (len(watched), ", ".join(watched).replace("*/", "")),
              "static void jb_vsync()   // a starting value is not a change",
              "{"] + ["    jb_vlast[%d] = %s;" % (k, g.var[v]) for k, v in enumerate(watched)] + ["}"]
    if saved:                                           # PAD-2133: kept on the machine over games and power cycles
        n = len(saved)
        L += ["static const char *const jb_skey[%d] = {%s};" % (n, ", ".join('"%s"' % k for _i, k, _a in saved)),
              "static long long *const jb_svar[%d] = {%s};" % (n, ", ".join("&" + g.var[prog["vars"][i]["name"]] for i, _k, _a in saved)),
              "static const bool jb_sall[%d] = {%s};   // everyone's (else the player up's)" % (n, ", ".join("true" if a else "false" for _i, _k, a in saved)),
              "static const long long jb_sstart[%d] = {%s};   // PAD-2266: each until one is kept" % (
                  n, ", ".join("%d" % start_of(prog["vars"][i]) for i, _k, _a in saved)),
              "static long long jb_slast[%d];" % n,
              "static int jb_sp = -9;   // whose values they hold (0: no game)",
              "static unsigned jb_sstamp;",
              "static void jb_saved()   // save what changed; on a new player up or a clear, read them again",
              "{",
              "    int p = jm_player();",
              "    unsigned st = jm_saved_stamp();",
              "    if (jb_sp != -9 && st == jb_sstamp)",
              "        for (int i = 0; i < %d; i++)" % n,
              "            if (*jb_svar[i] != jb_slast[i] && (jb_sall[i] || jb_sp > 0)) {",
              "                jm_saved_put(jb_skey[i], jb_sall[i] ? 0 : jb_sp, *jb_svar[i]);",
              "                jb_slast[i] = *jb_svar[i];",
              "            }",
              "    if (p != jb_sp || st != jb_sstamp) {",
              "        jb_sp = p; jb_sstamp = st;",
              "        for (int i = 0; i < %d; i++)" % n,
              "            jb_slast[i] = *jb_svar[i] = jb_sall[i] ? jm_saved_get(jb_skey[i], 0, jb_sstart[i]) : p > 0 ? jm_saved_get(jb_skey[i], p, jb_sstart[i]) : jb_sstart[i];"]
        if watched:
            L.append("        jb_vsync();   // PAD-2234: read back, not changed")
        L += ["    }",
              "}",
              "struct jb_sguard { jb_sguard() { jb_saved(); } ~jb_sguard() { jb_saved(); } };"]
    timed = [(i, s) for i, s in by.get("every", [])]
    left = [(i, s) for i, s in by.get("seconds_left", [])]
    for i, _s in timed:
        L.append("static long jb_every_%d;" % i)
    for i, _s in left:
        L.append("static bool jb_left_%d;" % i)
    # PAD-2235: a dividing Change block divides too, and a divide inside an If's then / else counts
    sums = {d.get("op") if d.get("k") == "op" else BC.OPS.get(BC.how(d))
            for d in _dicts(prog["scripts"]) if d.get("k") == "op" or d.get("op") == "change"}
    if "<<" in sums:                                    # PAD-2267
        L += ["static long long jb_shl(long long a, long long b) "
              "{ return b < 0 || b > 63 ? 0 : (long long)((unsigned long long)a << b); }"]
    if ">>" in sums:
        L += ["static long long jb_shr(long long a, long long b) { return b < 0 || b > 63 ? 0 : a >> b; }"]
    if "/" in sums:
        L += ["static long long jb_div(long long a, long long b) { return b ? a / b : 0; }"]
    # ---- PAD-2040's state and helpers
    if g.hoff:
        L.append("static long long jb_hoff[%d];   // Set a switch's hits: %s" % (len(g.hoff), ", ".join(g.hoff).replace("*/", "")))
    if timers:
        L += ["static long jb_t[%d];   // its timers' ends (jm_now ms, 0: not running): %s"
              % (len(timers), ", ".join(t["name"] for t in timers).replace("*/", "")),
              "static __attribute__((unused)) long long jb_tleft(int i) { long d = jb_t[i] ? jb_t[i] - jm_now() : 0; return d > 0 ? d : 0; }"]
    if combos:
        L += ["static int jb_cstep[%d];   // a combo's shots made so far" % len(combos),
              "static long jb_cat[%d];" % len(combos), "static int jb_chain;   // combos made in a row"]
    if stock:
        L.append("static int jb_stock;   // the game's own modes running now")
    for k, (_repeat, rows) in enumerate(g.fx):          # PAD-2369
        L += ["static const struct jm_show_step jb_fx%d[] = {   // fx, ms, colour, second, x, y, rate, GI, blend" % k]
        L += ["    { %d, %d, 0x%06x, 0x%06x, %d, %d, %d, %d, %d }," % r for r in rows] + ["};"]
    if "line" in g.used or menus:
        L.append(HELPERS["line"])
    if "award" in g.used:
        L.append(HELPERS["award"])
    if light:
        L.append(HELPERS["light"])
    if menus:
        L += _menu_helpers(menus)
    if watch:
        blocks = BW.block_ids(prog)
        g.ids = {id(b): i for i, (_p, b) in enumerate(blocks)}
        L += _watch_helpers(prog, g, len(blocks), watch)
    L.append("")
    regs = []

    def fn(sig, lines, reg):
        L.append(sig)
        L.append("{")
        if saved and reg:                               # PAD-2133: the saved values in and out of every moment
            L.append("    jb_sguard jb_sg; (void)jb_sg;")
        L.extend(lines)
        L.append("}")
        L.append("")
        if reg:
            regs.append(reg)

    if menus:
        lines = []
        for i, s in by.get("menu_pick", []):
            k = g.menu(s["hat"].get("menu"))
            if k is not None:
                lines += ["    if (i == %d) {   // script %d" % (k, i + 1)] + g.script(s, 2) + ["    }"]
        fn("static void jb_menu_picked(int i)", ["    (void)i;"] + lines, None)
    switchy = [(i, s) for i, s in by.get("switch", [])] + [(i, s) for i, s in by.get("combo", []) if s["hat"] in combos]
    switchy += by.get("drop_hit", [])                   # PAD-2789: a switch hit too, of any target of its bank
    if switchy:
        lines = []
        for i, s in sorted(switchy, key=lambda x: x[0]):
            h = s["hat"]
            w = h.get("when") if h.get("when") in WHEN else "running"
            gate = "" if w == "any" else ("run && " if w == "running" else "!run && ")
            if h["kind"] == "switch":
                lines += ["    if (%s1) {   // script %d: any switch" % (gate, i + 1)] + g.script(s, 2) + ["    }"]
                continue
            if h["kind"] == "drop_hit":                 # a target a mode's own jm_drop knocks down is no hit
                test = " || ".join("jm_is(sw, %s)" % _str(a) for a, _down in DR.hit_switches(port, h.get("what"))) or "0"
                lines += ["    if (%s(%s) && !jm_drop_moving(sw)) {   // script %d: %s"
                          % (gate, test, i + 1, hat_words(h).replace("*/", ""))] + g.script(s, 2) + ["    }"]
                continue
            k = combos.index(h)
            steps = combo_steps(h)[:COMBO_STEPS_MAX]
            ms = max(100, int(float(h.get("seconds")) * 1000)) if _pos_num(h.get("seconds")) else 3000
            lines += ["    if (%s1) {   // script %d: combo %s" % (gate, i + 1, str(h.get("name") or "").replace("*/", "")),
                      "        int s = jb_cstep[%d];" % k,
                      "        if (s && jm_now() - jb_cat[%d] > %d) s = 0;" % (k, ms)]
            for n, alts in enumerate(steps):
                test = " || ".join("jm_is(sw, %s)" % _str(a) for a in alts) or "0"
                lines.append("        %sif (s == %d && (%s)) s = %d;" % ("else " if n else "", n, test, n + 1))
            first = " || ".join("jm_is(sw, %s)" % _str(a) for a in (steps[0] if steps else [])) or "0"
            lines += ["        else if (s && (%s)) s = 1;" % first,
                      "        else s = -1;   // not its next shot: as it was",
                      "        if (s >= 0) {",
                      "            jb_cat[%d] = jm_now();" % k,
                      "            jb_cstep[%d] = s;" % k,
                      "            if (s == %d) {" % len(steps),
                      "                jb_cstep[%d] = 0;" % k,
                      "                jb_chain++;",
                      "                jm_log(\"combo %%s made (%%d in a row)\", %s, jb_chain);" % _str(h.get("name"))]
            lines += g.script(s, 4) + ["            }", "        }", "    }"]
        fn("static void jb_switch(const char *sw, int run)", ["    (void)sw; (void)run;"] + lines, None)

    start = ["    %s = %d;" % (g.var[v["name"]], start_of(v)) for v in prog["vars"] if v["reset"] == "mode"]
    start += ["    jb_every_%d = 0;" % i for i, _s in timed] + ["    jb_left_%d = false;" % i for i, _s in left]
    start += ["    jb_hoff[%d] = 0;" % i for i in range(len(g.hoff))]
    if light:
        start.append("    jb_lit = jb_lit_on = false;   // started: no longer lit (the runtime has its lamp back)")
    if menus:
        start.append("    jb_mopen = -1;")
    if "award" in g.used:
        start.append("    jb_award_until = 0;")
    for i, s in by.get("mode_start", []):
        start += ["    // script %d" % (i + 1)] + g.script(s, 1)
    if watched:
        start.append("    jb_vsync();   // PAD-2234: the values it starts with are not changes")
    if start:
        fn("static void start()", start, ".start = start")
    running = [(i, s) for i, s in by.get("shot", []) if s["hat"].get("when") != "idle"]
    if running or switchy:
        lines = []
        for i, s in running:
            lines += ["    if (jm_is(sw, %s)) {   // script %d" % (_str(s["hat"].get("shot")), i + 1)]
            lines += g.script(s, 2) + ["    }"]
        if switchy:
            lines.append("    jb_switch(sw, 1);")
        fn("static int shot(const char *sw)", lines + ["    return JM_GO_ON;"], ".shot = shot")
    if by.get("any_shot"):
        lines = ["    (void)sw;"]
        for i, s in by["any_shot"]:
            lines += ["    // script %d" % (i + 1)] + g.script(s, 1)
        fn("static void scored(const char *sw)", lines, ".scored = scored")
    if timed or left or menus or "award" in g.used:
        lines = []
        for i, s in timed:
            ms = max(100, int(float(s["hat"].get("seconds") or 1) * 1000)) if _pos_num(s["hat"].get("seconds")) else 1000
            lines += ["    if (jm_ms() - jb_every_%d >= %d) {   // script %d: every %s s" % (i, ms, i + 1, s["hat"].get("seconds")),
                      "        jb_every_%d += %d;" % (i, ms)] + g.script(s, 2) + ["    }"]
        for i, s in left:
            secs = _int(s["hat"].get("seconds"), 5)
            lines += ["    if (!jb_left_%d && jm_seconds_left() <= %d) {   // script %d" % (i, secs, i + 1),
                      "        jb_left_%d = true;" % i] + g.script(s, 2) + ["    }"]
        if menus:
            lines += ["    if (jb_mopen >= 0) {   // a menu is open: the clock stands still, and it picks itself at its time",
                      "        jm_set_seconds(jb_msecs);",
                      "        if (jm_now() >= jb_mdead) jb_menu_pick();",
                      "    }"]
        if "award" in g.used:
            lines += ["    if (jb_award_until && jm_now() >= jb_award_until) {",
                      "        jb_award_until = 0;",
                      "        jm_text(%d, \"\");" % LINE_AWARD,
                      "        jm_text(%d, \"\");" % LINE_AWARD_SUB,
                      "    }"]
        fn("static void tick()", lines, ".tick = tick")
    ends = by.get("mode_end", []) + by.get("video_done", [])
    if ends or menus:
        lines = ["    (void)why;"]
        if menus:
            lines.append("    jb_menu_shut();")
        for i, s in by.get("video_done", []):
            lines += ["    if (jm_video_outcome() >= 0) {   // script %d: its video mode played to its end" % (i + 1)]
            lines += g.script(s, 2) + ["    }"]
        for i, s in by.get("mode_end", []):
            lines += ["    // script %d" % (i + 1)] + g.script(s, 1)
        fn("static void end(const char *why)", lines, ".end = end")
    idle = [(i, s) for i, s in by.get("shot", []) if s["hat"].get("when") in ("idle", "any")]
    if idle or light or switchy:
        lines = []
        for i, s in idle:
            lines += ["    if (jm_is(sw, %s)) {   // script %d" % (_str(s["hat"].get("shot")), i + 1)]
            lines += g.script(s, 2) + ["    }"]
        if light:
            lines += ["    if (jb_lit && jm_is(sw, jb_lit_shot)) {   // lit: its shot starts it",
                      "        jm_log(\"%s hit while lit: start\", sw);",
                      "        jm_start();",
                      "    }"]
        if switchy:
            lines.append("    jb_switch(sw, 0);")
        fn("static void idle(const char *sw)", lines, ".idle = idle")
    if by.get("played") or stock:                       # PAD-1512: the game's own modes and multiballs
        lines = []
        if stock:
            lines += ["    if (started) jb_stock++;", "    else if (jb_stock > 0) jb_stock--;"]
        for i, s in by.get("played", []):
            m = _str(s["hat"].get("mode"))
            lines += ["    if (started == %d && (jm_is(name, %s) || jm_is(cls, %s))) {   // script %d"
                      % (0 if s["hat"].get("when") == "ended" else 1, m, m, i + 1)]
            lines += g.script(s, 2) + ["    }"]
        if not by.get("played"):
            lines.insert(0, "    (void)name; (void)cls;")
        fn("static void game_mode(const char *name, const char *cls, int started)", lines, ".game_mode = game_mode")
    places = [(i, s) for i, s in by.get("game_mode", []) if place_name(s["hat"])]
    if places:                                          # PAD-2042 (API 15): in the place of the game's own modes
        names = []
        for _i, s in places:
            if place_name(s["hat"]) not in names:
                names.append(place_name(s["hat"]))
        lines = []
        for i, s in places:
            m = _str(place_name(s["hat"]))
            lines += ["    if (jm_is(name, %s) || jm_is(cls, %s)) {   // script %d" % (m, m, i + 1)]
            lines += g.script(s, 2) + ["    }"]
        fn("static void place(const char *name, const char *cls)", lines, ".place = place")
        regs.append(".place_of = %s" % _str(" %s " % " ".join(re.sub(r"\s+", "_", n) for n in names)))
    # ---- API 14 (PAD-2040)
    if timers or combos or light or watched or watch or by.get("ball_saved"):
        lines = ["    jb_look();"] if watch else []
        if watched:                                     # PAD-2234: each against the value last seen, then its scripts
            nw = len(watched)
            lines += ["    long long jb_vnow[%d] = {%s};" % (nw, ", ".join(g.var[v] for v in watched)),
                      "    bool jb_vhit[%d];" % nw,
                      "    for (int k = 0; k < %d; k++) {   // taken in first: a script that sets it runs once" % nw,
                      "        jb_vhit[k] = jb_vnow[k] != jb_vlast[k];",
                      "        jb_vlast[k] = jb_vnow[k];",
                      "    }"]
            for i, s in by.get("var_changed", []):
                h = s["hat"]
                if h.get("var") not in watched:
                    continue
                k = watched.index(h.get("var"))
                w = h.get("when") if h.get("when") in WHEN else "running"
                gate = "" if w == "any" else ("jm_running() && " if w == "running" else "!jm_running() && ")
                test = " && jb_vnow[%d] == %dLL" % (k, _int(h.get("value"), 0)) if h.get("test") == "is" else ""
                lines += ["    if (%sjb_vhit[%d]%s) {   // script %d: %s" % (gate, k, test, i + 1,
                                                                       hat_words(h).replace("*/", ""))]
                lines += g.script(s, 2) + ["    }"]
        if by.get("ball_saved"):                        # PAD-2743: once for each ball a ball save gave back
            lines += ["    static unsigned jb_saves;", "    for (; jb_saves != jm_ball_saves(); jb_saves++) {"]
            for i, s in by["ball_saved"]:
                w = s["hat"].get("when") if s["hat"].get("when") in WHEN else "running"
                gate = {"any": "true", "running": "jm_running()"}.get(w, "!jm_running()")
                lines += ["        if (%s) {   // script %d" % (gate, i + 1)] + g.script(s, 3) + ["        }"]
            lines.append("    }")
        for k, t in enumerate(timers):
            lines += ["    if (jb_t[%d] && jm_now() >= jb_t[%d]) {   // timer %s ran out" % (k, k, t["name"].replace("*/", "")),
                      "        jb_t[%d] = 0;" % k,
                      "        jm_log(\"timer %%s ran out\", %s);" % _str(t["name"])]
            for i, s in by.get("timer_done", []):
                if g.timer(s["hat"].get("timer")) == k:
                    lines += ["        // script %d" % (i + 1)] + g.script(s, 2)
            lines.append("    }")
        for k, h in enumerate(combos):
            ms = max(100, int(float(h.get("seconds")) * 1000)) if _pos_num(h.get("seconds")) else 3000
            lines += ["    if (jb_cstep[%d] && jm_now() - jb_cat[%d] > %d) { jb_cstep[%d] = 0; jb_chain = 0; }   // too slow"
                      % (k, k, ms, k)]
        if light:
            lines += ["    if (jb_lit && !jb_lit_on && !jm_running())   // lit again after a ball's end gave its lamp back",
                      "        jb_lit_on = jm_lamp(jb_lit_lamp, jb_lit_rgb, jb_lit_blink) != 0;"]
        fn("static void always()", lines, ".always = always")
    balls = by.get("ball_end", []) + by.get("drain", [])
    kept = [v for v in prog["vars"] if v["reset"] == "kept"]
    if balls or timers or combos or light or menus or stock or kept:
        lines = ["    if (jm_is(what, \"game\")) {   // a new game: nothing carried over from the last one"]
        if timers:
            lines.append("        memset(jb_t, 0, sizeof jb_t);")
        if combos:
            lines.append("        memset(jb_cstep, 0, sizeof jb_cstep); jb_chain = 0;")
        if light:
            lines.append("        jb_lit = jb_lit_on = false;")
        if menus:
            lines.append("        memset(jb_mgot, 0, sizeof jb_mgot);")
        if stock:
            lines.append("        jb_stock = 0;")
        for v in kept:                                  # PAD-2266: kept until the game ends, as on the other makers
            lines.append("        %s = %d;" % (g.var[v["name"]], start_of(v)))
        if kept and watched:
            lines.append("        jb_vsync();   // a new game's values are not changes")
        lines.append("    }")
        for i, s in by.get("drain", []):
            lines += ["    if (jm_is(what, \"drain\")) {   // script %d" % (i + 1)] + g.script(s, 2) + ["    }"]
        lines.append("    if (jm_is(what, \"end\")) {")
        if combos:
            lines.append("        memset(jb_cstep, 0, sizeof jb_cstep); jb_chain = 0;")
        if light:
            lines.append("        jb_lit_on = false;   // the ball's end gives its lamp back to the game; always() lights it again")
        for i, s in by.get("ball_end", []):
            lines += ["        // script %d" % (i + 1)] + g.script(s, 2)
        lines.append("    }")
        fn("static void ball(const char *what)", lines, ".ball = ball")
    if menus:
        fn("static void button(const char *which)", [
            "    if (jb_mopen < 0) return;",
            "    int n = JB_M[jb_mopen].n;",
            "    if (jm_is(which, \"left\")) jb_msel = (jb_msel + n - 1) % n;",
            "    else if (jm_is(which, \"right\")) jb_msel = (jb_msel + 1) % n;",
            "    else if (jm_is(which, \"action\")) { jb_menu_pick(); return; }",
            "    jb_menu_show();"], ".button = button")
    if by.get("switch"):                                # PAD-2040: "when any switch is hit" hears them all
        L.append("JM_HEARS_EVERY_SWITCH;")
    # the struct's order (C++ designated initializers): API 15's place_of, place last
    regs = [r for r in regs if not r.startswith(".place")] + sorted((r for r in regs if r.startswith(".place")), reverse=True)
    L.append("JM_REGISTER({ .api = JM_API%s });" % "".join(", " + r for r in regs))
    text = "\n".join(L) + "\n"
    if ("#include <string.h>" not in text) and "memset(" in text:
        text = text.replace('#include "jjp_mode.h"\n', '#include "jjp_mode.h"\n#include <string.h>\n', 1)
    return text


def _cond_kinds(prog):
    return {v.get("k") for s in prog["scripts"] for v in _values(s["do"])}


def _menu_helpers(menus):
    """A menu on the stage's text lines: its title, the choice shown (the flipper buttons step it), and how to pick."""
    rows = []
    for m in menus:
        items = ", ".join(_str(i) for i in m["items"][:MENU_ITEMS_MAX]) or '""'
        rows.append("    { %s, { %s }, %d, %d, %d, %d, 0x%06x },   // %s" % (
            _str(m["title"]), items, max(1, min(MENU_ITEMS_MAX, len(m["items"]))), m["default"], m["seconds"],
            0 if m["hold"] == "none" else 1, _rgb(m["color"]), m["name"].replace("*/", "")))
    n = len(menus)
    return [
        "struct jb_menu_t { const char *title; const char *items[%d]; int n, dflt, secs, hold; unsigned rgb; };" % MENU_ITEMS_MAX,
        "static const jb_menu_t JB_M[%d] = {" % n] + rows + ["};",
        "static int jb_mopen = -1, jb_msel, jb_msecs, jb_mgot[%d];   // the open menu, its choice, the clock it froze, the picks" % n,
        "static long jb_mdead;",
        "static void jb_menu_picked(int i);",
        "static void jb_menu_show(void)",
        "{",
        "    const jb_menu_t *m = &JB_M[jb_mopen];",
        "    char b[64];",
        "    snprintf(b, sizeof b, \"<  %s  >\", m->items[jb_msel] ? m->items[jb_msel] : \"\");",
        "    jb_line(%d, m->title, 10, 28, 80, 8, m->rgb);" % LINE_MENU,
        "    jb_line(%d, b, 5, 40, 90, 13, 0xffffff);" % (LINE_MENU + 1),
        "    jb_line(%d, \"FLIPPERS TO CHOOSE - ACTION TO PICK\", 20, 57, 60, 4, m->rgb);" % (LINE_MENU + 2),
        "}",
        "static void jb_menu_shut(void)",
        "{",
        "    if (jb_mopen < 0) return;",
        "    if (JB_M[jb_mopen].hold) jm_hold_ball(0);",
        "    jm_buttons(0);",
        "    jm_text(%d, \"\"); jm_text(%d, \"\"); jm_text(%d, \"\");" % (LINE_MENU, LINE_MENU + 1, LINE_MENU + 2),
        "    jb_mopen = -1;",
        "}",
        "static __attribute__((unused)) void jb_menu_open(int i)",
        "{",
        "    if (!jm_running()) { jm_log(\"menu %s: only while it runs\", JB_M[i].title); return; }",
        "    if (jb_mopen >= 0) return;",
        "    jb_mopen = i;",
        "    jb_msel = JB_M[i].dflt - 1;",
        "    jb_msecs = jm_seconds_left();",
        "    jb_mdead = jm_now() + JB_M[i].secs * 1000L;",
        "    if (!jm_buttons(1)) jm_log(\"menu %s: this game's flipper buttons cannot be read; it picks itself\", JB_M[i].title);",
        "    if (JB_M[i].hold) jm_hold_ball(1);",
        "    jm_log(\"menu %s open\", JB_M[i].title);",
        "    jb_menu_show();",
        "}",
        "static __attribute__((unused)) void jb_menu_close(int i) { if (jb_mopen == i) jb_menu_shut(); }",
        "static void jb_menu_pick(void)",
        "{",
        "    int i = jb_mopen;",
        "    if (i < 0) return;",
        "    jb_mgot[i] = jb_msel + 1;",
        "    jm_log(\"menu %s: picked %d (%s)\", JB_M[i].title, jb_mgot[i], JB_M[i].items[jb_msel]);",
        "    jb_menu_shut();",
        "    jb_menu_picked(i);",
        "}"]
