"""Blocks modes on a Pinball Brothers game (PAD-2035): the Jersey Jack blocks program, played by PAD's PB runtime.

A PB mode made of blocks is a ``.mode`` file (its settings: start, scoring shots, seconds, sounds, lamps, screen) and
beside it ``<the same name>.blocks.json``: the program the Modes tab's Blocks editor makes, in the format of
``pinball_decryptor/plugins/jjp/block_modes.py`` (the same editor, the same checks). Nothing is compiled on the user's
PC: mkpbmodes writes the program into ``padmodes.cfg`` as compact lines under its mode, and the runtime's interpreter
(``tools/padvm/pbblocks.h``) plays them inside the game:

    bvars <reset> ...            one per variable: 0 starts at 0 each time the mode starts, 1 kept between runs,
                                 2 saved on the machine (each player's), 3 saved for everyone (PAD-2133)
    bstart <number> ...          where each variable starts, in bvars' order; only when one is not 0 (PAD-2266)
    bsave <variable> <key>       a saved variable's key in pad_saved.progress (PAD-2133)
    btimers <n>                  the program's timers
    bfile <file>                 one per file of its own it plays (sounds, music, clips), in order: their numbers
    bstock <g> ...               the game's own modes "a game mode of its own runs" watches
    bs <hat> <body>              one per script

A body is ``<count> <statement> ...``; a statement, a value and a condition are a word and its arguments (WORDS, in
pbblocks.h's order). Numbers are whole; switches, lamps, coils and sounds the game's own numbers; a game mode ``t:<hex>``
(a timed mode) or ``m:<hex>`` (a multiball); a text ``'`` and the text, percent-encoded. Colours of the game's lamps
are its own 0x00RRGGBB (0-15 a channel), a colour on the screen 0xRRGGBB.

PAD-2036 adds Spike 2's drawn light shows (``show``: a ready-made one, one of the program's ``shows`` or the block's own
steps, painted over the lamps' places on the playfield, the port's ``lamp_xy``), the game's own light shows
(``game_show``: its leffs, the port's ``game_shows``), the HUD's gauge and the panel's number (``hud_gauge``,
``hud_progress``) and menus (``menu_open``, ``menu_close``, the ``menu_pick`` When block and value), with these lines:

    bxy <id> <x> <y> ...         the placed lamps (x 0-300 across, y 0-600 down), the GI's left out
    bgi <id> ...                 the GI lamps (a word GI in the name): dark, flashing or the game's as a step says
    bfx <repeat> <n> <fx> <ms> <a> <b> <x> <y> <rate> <gi> <blend> ...   one drawn show (its steps), numbered in order
    bmenu <hold> <default> <seconds> <rgb> <n> <title> <item> ...        one menu, numbered in order
    bbuttons <left> <right> <action>   the buttons a menu is driven with, and the flippers block's

What a PB game cannot do is left out of the palette (``catalogue``), each with its reason (core/block_reasons.py): the
flippers but on a FAST Neuron (the other boards switch every coil at once), the weapon multiplier, and a lamp being
fitted (every PB lamp is).
"""
import importlib.util
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SUFFIX = ".blocks.json"

_BW = []
_JB = []


def bw():
    """core/block_watch.py, loaded once by its path as :func:`jb` is (PAD-2392)."""
    if not _BW:
        spec = importlib.util.spec_from_file_location(
            "pad_block_watch", os.path.join(REPO, "pinball_decryptor", "core", "block_watch.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _BW.append(mod)
    return _BW[0]


def jb():
    """The Jersey Jack blocks module (the program's format and its checks), loaded once by its path."""
    if not _JB:
        p = os.path.join(REPO, "pinball_decryptor", "plugins", "jjp", "block_modes.py")
        spec = importlib.util.spec_from_file_location("pad_jjp_block_modes", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _extend(mod)
        _JB.append(mod)
    return _JB[0]


def _extend(J):
    """PAD-2038: PB's own copy of the Jersey Jack blocks also has Spike 2's When the game starts one of its modes
    (``game_mode``, the mode runs in that mode's place) and Let the game's mode run (``place_pass``)."""
    # PAD-2042: the Jersey Jack blocks have them too now: only what is missing
    J.HATS = tuple(J.HATS) + (() if "game_mode" in J.HATS else ("game_mode",))
    J.OPS = tuple(J.OPS) + (() if "place_pass" in J.OPS else ("place_pass",))
    J.IDLE_HATS = tuple(J.IDLE_HATS) + (() if "game_mode" in J.IDLE_HATS else ("game_mode",))
    words, stmts = J.hat_words, J.stmt_words
    J.hat_words = lambda h: ("when the game starts its %s (in its place)" % (place_name(h) or "(no mode)")
                             if h.get("kind") == "game_mode" else words(h))
    J.stmt_words = lambda b: "Let the game's mode run" if b.get("op") == "place_pass" else stmts(b)


def place_name(h):
    """A game-mode hat's mode: its name, as the editor saved it."""
    return str((h or {}).get("name") or "").strip()


#: what PB plays (pbblocks.h)
HATS = ("mode_start", "mode_end", "shot", "any_shot", "switch", "every", "seconds_left", "played", "ball_end",
        "drain", "timer_done", "combo", "menu_pick", "game_mode",
        "var_changed", "video_done",                                    # PAD-2369
        "ball_saved",                                                   # PAD-2743
        "drop_hit")                                                     # PAD-2789
OPS = ("start_mode", "light_mode", "unlight_mode", "end_mode", "add_time", "set_time", "multiball", "ball_save",
       "score", "set", "change", "set_hits", "timer_start", "timer_stop", "if", "words", "hud_text", "hud_counter",
       "hud_award", "jjp_title", "panel", "jjp_lamp", "jjp_lamp_fade", "jjp_lamp_off", "lights_off", "light_show",
       "light_show_off", "jjp_sound", "hold_ball", "game_sounds", "music_duck", "jjp_coil", "log", "sound", "music", "clip",
       # PAD-2036
       "show", "game_show", "hud_gauge", "hud_progress", "menu_open", "menu_close",
       # PAD-2038
       "place_pass",
       # PAD-2369
       "online_add", "flippers",
       "ball_save_stop",                                               # PAD-2743
       # PAD-2691
       "drop",
       # PAD-2711: a block of the user's own: its stack is put in its place first
       "my")
VALUES = ("num", "var", "hits", "scored", "total", "secs_left", "balls", "player", "timer_left", "combo_chain",
          "combo_steps", "op", "menu_pick", "setting", "all_played",      # PAD-2367: the last two
          "video_result")                                               # PAD-2369
CONDS = ("cmp", "and", "or", "not", "running", "can_start", "lit", "stock", "played",
         "video_playing",                                               # PAD-2369
         "ball_save_on",                                                # PAD-2743
         "drops")                                                       # PAD-2748
#: PAD-2743: the ball save block with its light, grace, limit and stop reads and writes the game's own timer
SAVER = ("save_add", "ball_save_mode", "tm_running", "live_balls")
SAVE_OPTS = ("flash_ms", "grace_ms", "launch", "again", "max_saves", "insert")
#: the game's places (the port's addr) a block needs; a game without one is offered no such block
NEEDS = {"drain": ("live_balls",), "multiball": ("ball_set", "live_balls"), "ball_save": ("save_add",),
         "ball_save_stop": SAVER, "ball_save_on": SAVER, "ball_saved": ("live_balls",),            # PAD-2743
         "balls": ("live_balls",), "music": ("music_off", "music_on"), "jjp_lamp_fade": ("lamp_colors",),
         "stock": ("tm_running",), "played": ("tm_running",), "all_played": ("tm_running",), "game_show": ("leff_start", "leff_stop"),
         "game_mode": ("place",), "place_pass": ("place",)}     # PAD-2038: "place" = the game's mode starts found
#: the words of padmodes.cfg's block lines, in pbblocks.h's PB_W order (a test holds the two the same)
WORDS = ("start", "end", "shot", "anyshot", "switch", "every", "left", "played", "ballend", "drain", "timer", "combo",
         "startm", "endm", "addt", "sett", "setl", "mb", "save", "score", "set", "chg", "if", "gsnd", "lamp",
         "lampoff", "title", "coil", "log", "light", "unlight", "alloff", "fade", "show", "showoff", "sethits",
         "tstart", "tstop", "words", "hud", "ctr", "award", "panel", "snd", "music", "clip",
         "n", "v", "h", "sc", "tot", "sl", "b", "p", "tl", "cc", "cs", "o",
         "cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f",
         # PAD-2036
         "pick", "fx", "gshow", "gauge", "prog", "mopen", "mclose", "pk",
         "place", "pass",                             # PAD-2038: last, so the others keep their numbers
         "startn", "endn",                            # PAD-2240: start / end another of your modes, by file name
         "logn",                                      # PAD-2413: a log line of a number: its name, then the value
         "at",                                        # PAD-2392: Try it: this block runs now
         "st", "ap",                                  # PAD-2367: a setting row of the mode's, its start_all modes played
         "hold", "hear", "duck",                      # PAD-2367: hold_ball, game_sounds, music_duck
         "vchg", "vdone", "vres", "vplay", "onadd", "flip",    # PAD-2369
         "drop",                                     # PAD-2691: up?, how many coils, then each: coil, made = down?, its switches
         "saver", "saveoff", "saved", "saveon",       # PAD-2743: the full ball save, its stop, a ball saved, is one on
         "dhit",                                     # PAD-2789: a drop target hit: when, how many switches, then each: switch, made = down?
         "dst")                                      # PAD-2748: are drop targets up (0), partly down (1) or down (2): which, how many switches, then each: switch, made = down?
ARITH = ("+", "-", "*", "/", "&", "|", "^", "&~", "<<", ">>")    # PAD-2267: the bits last, so the others keep their numbers
CMPS = ("<", "<=", "=", "!=", ">=", ">")
WHEN = {"running": 0, "idle": 1, "any": 2}
#: pbblocks.h's limits
VARS_MAX, SCRIPTS_MAX, FILES_MAX, STRIP_LAMPS, HELD_MAX, CODE_MAX = 32, 64, 16, 64, 64, 8192
SHOWS = 8
TEXT_MAX = 60
HOLD_MS = (100, 5000)
#: PAD-2036: the menus' holds (the drawn shows' patterns and GI settings: block_modes.py FX_ORDER, GI_ORDER)
MENU_HOLDS = ("lane", "scoop", "none")
FX_TABLES, FX_STEPS_ALL, GI_LAMPS, XY_LAMPS = 24, 256, 64, 320
_GI_RE = re.compile(r"(^|[^A-Z])GI([^A-Z]|$)")

def is_gi(name):
    """A GI lamp: GI a word of its own in its name."""
    return bool(_GI_RE.search(str(name or "").upper()))


def menu_buttons(port):
    """(left, right, action): the game's switches a menu is driven with (Action: the launch button, else Start)."""
    sw = _lower((port or {}).get("switch_ids"))
    act = sw.get("launch_button")
    return sw.get("left_button"), sw.get("right_button"), act if act is not None else sw.get("start_button")


def places(port):
    """PAD-2038: the game's own modes a mode may run in the place of (its starts and the calls to them were found)."""
    port = port or {}
    gm = port.get("game_mode_addr") or {}
    if not port.get("place_calls"):
        return []
    return [n for n in port.get("place_modes") or () if n in gm]


def catalogue(port):
    """{hats, ops, values, conds}: the blocks this game's palette offers (the game has the places they need)."""
    have = set((port or {}).get("addr") or ())
    if places(port):
        have.add("place")
    ok = lambda k: all(a in have for a in NEEDS.get(k, ()))         # noqa: E731
    out = {"hats": [h for h in HATS if ok(h)], "ops": [o for o in OPS if ok(o)],
           "values": [v for v in VALUES if ok(v)], "conds": [c for c in CONDS if ok(c)]}
    if not (port or {}).get("lamp_xy"):
        out["ops"] = [o for o in out["ops"] if o != "show"]
    if not (port or {}).get("game_shows"):
        out["ops"] = [o for o in out["ops"] if o != "game_show"]
    if not jb().DR.drops(port):                                                  # PAD-2691
        out["ops"] = [o for o in out["ops"] if o != "drop"]
        out["hats"] = [h for h in out["hats"] if h != "drop_hit"]                # PAD-2789
        out["conds"] = [c for c in out["conds"] if c != "drops"]                 # PAD-2748
    # parity: only a FAST Neuron switches a driver by itself; the other boards' one switch is every coil's (PAD-2369)
    if (port or {}).get("proto") != "fast" or None in menu_buttons(port):
        out["ops"] = [o for o in out["ops"] if o != "flippers"]
    if None in menu_buttons(port):
        out["hats"] = [h for h in out["hats"] if h != "menu_pick"]
        out["ops"] = [o for o in out["ops"] if o not in ("menu_open", "menu_close")]
        out["values"] = [v for v in out["values"] if v != "menu_pick"]
    if not (port or {}).get("game_mode_addr"):
        out["hats"] = [h for h in out["hats"] if h != "played"]
        out["conds"] = [c for c in out["conds"] if c not in ("played", "stock")]
        out["values"] = [v for v in out["values"] if v != "all_played"]          # PAD-2367
    return out


# ============================================================================ names -> the game's numbers
def _lower(table):
    return {str(k).lower(): v for k, v in (table or {}).items()}


def place_in(lst, key):
    """PAD-2367: a setting key's place in *lst* (the bset line), put there the first time; None for no key."""
    key = str(key or "").strip()
    if not key:
        return None
    if key not in lst:
        lst.append(key)
    return lst.index(key)


class _Names:
    def __init__(self, port):
        port = port or {}
        self.set = []                                    # PAD-2367: the setting keys the program reads
        self.sw = _lower(port.get("switch_ids"))
        self.lamp = _lower(port.get("lamp_ids"))
        self.coil = _lower(port.get("coil_ids"))
        self.snd = _lower(port.get("sound_ids"))
        self.holds = {str(c).lower() for c in port.get("coil_holds") or ()}
        self.gm = {k: v for k, v in (port.get("game_mode_addr") or {}).items()}

    @staticmethod
    def _id(table, name):
        k = "_".join(str(name or "").split()).lower()
        return table.get(k)

    def switch(self, n):
        return self._id(self.sw, n)

    def lamp_id(self, n):
        return self._id(self.lamp, n)

    def coil_id(self, n):
        return self._id(self.coil, n)

    def sound(self, n):
        return self._id(self.snd, n)

    def game_mode(self, n):
        g = self.gm.get(str(n or "").strip())
        return "%s:%s" % ("t" if g[0] == "timed" else "m", g[1]) if g else None

    def setting(self, key):
        return place_in(self.set, key)


def strip_lamps(b, names):
    """A light show's lamps: its pattern ("TOUR_%d", 1 to 5) or one lamp's name -> the game's lamp numbers."""
    pat = str(b.get("lamps") or "")
    J = jb()
    if "%" not in pat:
        i = names.lamp_id(pat)
        return [i] if i is not None else []
    out = []
    first, last = J._int(b.get("first"), 0), J._int(b.get("last"), 0)
    for n in range(first, min(last, first + 200) + 1):
        try:
            i = names.lamp_id(pat % n)
        except (TypeError, ValueError):
            return []
        if i is not None and i not in out:
            out.append(i)
    return out[:STRIP_LAMPS]


def lamp_rgb(c):
    """#rrggbb -> the game's lamp colour (0x00RRGGBB, 0-15 a channel)."""
    v = jb()._rgb(c)
    return sum(((((v >> sh) & 255) * 15 + 127) // 255) << sh for sh in (16, 8, 0))


def blink_mode(per_second):
    """Flashes a second (0 solid) -> the game's lamp mode (lamp_set_mode: 1 on, 2 slow, 3 medium, 4 fast, 5 faster)."""
    return 1 if per_second <= 0 else 2 if per_second == 1 else 3 if per_second == 2 else 4 if per_second <= 5 else 5


# ============================================================================ the program's own files
def files_used(program):
    """[file] of the mode's own the program plays: its sounds, music and clips, in their order."""
    J = jb()
    out = []

    def stmt(b, _path):
        key = {"sound": "sound", "music": "bed", "clip": "clip"}.get(b.get("op"))
        v = str(b.get(key) or "") if key else ""
        if J.FILE_RE.match(v) and v not in out:
            out.append(v)
    for s in J.flat(program)["scripts"]:
        J._walk(s["do"], stmt, [])
    return out


def starts_itself(program):
    """It has a Start the mode or a Light the mode block: its start rule can be its own."""
    J = jb()
    got = []
    for s in J.flat(program)["scripts"]:
        J._walk(s["do"], lambda b, _p: got.append("other" if b.get("mode") else b.get("op")), [])
    return "start_mode" in got or "light_mode" in got


def modes_started(program):
    """PAD-2240: the modes (by file name, no .mode) this program's Start the mode blocks start."""
    J = jb()
    got = []
    for s in J.flat(program)["scripts"]:
        J._walk(s["do"], lambda b, _p: got.append(b["mode"]) if b.get("op") == "start_mode" and b.get("mode")
                else None, [])
    return got


# ============================================================================ checks
def problems(program, names, port, files=None, marks=None):
    """What stops this program playing on the game as it says: the Jersey Jack checks, then PB's own."""
    J = jb()
    return J.MY.problems(J.normalize(program), lambda p, m: _problems(p, names, port, files, m), marks)


def _problems(program, names, port, files, marks):
    """:func:`problems` of a program with no block of the user's own left in it (PAD-2711)."""
    J = jb()
    prog = J.normalize(program)
    names = dict(names or {}, drops=J.DR.choices(port))                          # PAD-2691
    cat = catalogue(port)
    title = (port or {}).get("title", "this game")
    jm = []                                  # PAD-2223: the rows each line is about (core/row_marks.py)
    out = [p for p in J.problems(prog, names, marks=jm) if "a block this game cannot run" not in p]
    at = {}
    nm = _Names(port)
    placed = set()
    if len(prog["vars"]) > VARS_MAX:
        out.append("A mode has up to %d variables." % VARS_MAX)
    if len(prog["scripts"]) > SCRIPTS_MAX:
        out.append("A mode has up to %d scripts." % SCRIPTS_MAX)
    if len(files_used(prog)) > FILES_MAX:
        out.append("A mode's blocks play up to %d files of its own." % FILES_MAX)
    for si, s in enumerate(prog["scripts"]):
        n0 = len(out)
        h = s["hat"]
        where = "Script %d (%s)" % (si + 1, J.hat_words(h))
        if h["kind"] not in cat["hats"]:
            out.append("%s: %s cannot run this script" % (where, title))
        if h["kind"] == "played" and str(h.get("mode") or "").strip() and nm.game_mode(h.get("mode")) is None:
            out.append("%s: %s is not one of %s's own modes" % (where, h.get("mode"), title))
        if h["kind"] == "game_mode" and "game_mode" in cat["hats"]:
            n = place_of(h, port)
            if not n:
                if "%s: none of the game's modes is picked." % where not in out:
                    out.append("%s: none of the game's modes is picked." % where)
            elif n in placed:
                out.append("%s: another script already runs in the place of the game's %s. Use one script for "
                           "each of the game's modes." % (where, n))
            placed.add(n)
        J.RM.mark(at, out, n0, ["scripts", si, "hat"])
        cur = []                             # (where its lines start, its path) of the block checked last

        def stmt(b, _path, where=where, cur=cur, si=si):
            if cur:
                J.RM.mark(at, out, *cur.pop())
            cur.append((len(out), ["scripts", si, "do"] + _path))
            op = b.get("op")
            if op not in cat["ops"]:
                out.append("%s: a block %s cannot run (%s)" % (where, title, J.stmt_words(b) if op in J.OPS else op))
                return
            if op == "jjp_coil" and J._int(b.get("ms"), 0) > 0:
                c = "_".join(str(b.get("coil") or "").split()).lower()
                if c and c not in nm.holds:
                    out.append("%s: %s can only fire %s, not hold it: set its time to 0" % (where, title, b.get("coil")))
                elif not HOLD_MS[0] <= J._int(b.get("ms"), 0) <= HOLD_MS[1]:
                    out.append("%s: a coil is held %d to %d ms" % (where, HOLD_MS[0], HOLD_MS[1]))
            if op == "light_show":
                if J._int(b.get("strip"), 0) not in range(SHOWS):
                    out.append("%s: the light show number is 1 to %d" % (where, SHOWS))
                elif b.get("lamps") and not strip_lamps(b, nm):
                    out.append("%s: the light show's lamps are not on %s" % (where, title))
            if op == "game_show" and str(b.get("name") or "") not in ((port or {}).get("game_shows") or {}):
                out.append("%s: %s has no light show of its own called %s" % (where, title, b.get("name") or "(none)"))
            if op == "hud_counter" and not 1 <= J._int(b.get("counter"), 1) <= 3:
                out.append("%s: a counter is number 1, 2 or 3" % where)
            for v in J._values({k: v for k, v in b.items() if k not in ("then", "else")}):
                k = v.get("k")
                if k in J.VALUES and k not in cat["values"]:
                    out.append("%s: %s has no value %s" % (where, title, k.replace("_", " ")))
                elif k in J.CONDS and k not in cat["conds"]:
                    out.append("%s: %s cannot tell %s" % (where, title, k.replace("_", " ")))
                elif k == "played" and str(v.get("mode") or "").strip() and nm.game_mode(v.get("mode")) is None:
                    out.append("%s: %s is not one of %s's own modes" % (where, v.get("mode"), title))
        J._walk(s["do"], stmt, [])
        if cur:
            J.RM.mark(at, out, *cur.pop())
    out += [p for p in place_problems(prog) if p not in out]     # PAD-2042: the Jersey Jack checks have them too
    if prog.get("shows"):
        if len(prog["shows"]) > FX_TABLES:
            out.append("A mode has up to %d light shows of its own." % FX_TABLES)
    try:
        g = _Cfg(prog, port, files_used(prog))
        for s in prog["scripts"]:
            g.body(s["do"])
        if len(g.fx) > FX_TABLES or sum(len(st) for _r, st in g.fx) > FX_STEPS_ALL:
            out.append("The mode's light shows have more steps than the game's runtime keeps (%d): use fewer." % FX_STEPS_ALL)
    except Exception:                                    # noqa: BLE001 - the problems above say why
        pass
    try:
        if len(" ".join(cfg_lines(prog, port, files_used(prog)))) // 2 > CODE_MAX:
            out.append("The program is too big for the game's runtime: split it into two modes.")
    except Exception:                                    # noqa: BLE001 - the problems above say why
        pass
    if marks is not None:
        marks.extend(J.RM.merge(J.RM.marks_of(out, at), jm))
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


# ============================================================================ padmodes.cfg's lines
def text(s):
    """A text word: ' and the text (printable ASCII, TEXT_MAX long), with space, %, ' and \\ percent-encoded."""
    s = "".join(c for c in str(s or "") if 32 <= ord(c) < 127)[:TEXT_MAX]
    return "'" + "".join("%%%02X" % ord(c) if c in " %'\\" else c for c in s)


class _Cfg:
    def __init__(self, prog, port, files):
        self.port = port
        J = jb()
        self.J = J
        self.prog = prog
        self.nm = _Names(port)
        self.var = {v["name"]: i for i, v in enumerate(prog["vars"])}
        self.timers = {t["name"].lower(): i for i, t in enumerate(prog.get("timers") or []) if t["name"]}
        self.combos = [s["hat"] for s in prog["scripts"] if s["hat"]["kind"] == "combo"][:J.COMBOS_MAX]
        self.combo_at = {}
        for k, h in enumerate(self.combos):
            self.combo_at.setdefault(str(h.get("name") or "").strip().lower(), k)
        self.files = list(files)
        self.stock = False
        self.port = port or {}
        self.menus = {m["name"].lower(): k for k, m in enumerate(prog.get("menus") or []) if m["name"]}
        self.fx, self._fx_at = [], {}                    # the drawn shows' tables: (repeat, [step]), and by key

    def file(self, name):
        name = str(name or "")
        return self.files.index(name) if name in self.files else -1

    def val(self, v):
        J = self.J
        if not isinstance(v, dict):
            return "n 0"
        k = v.get("k")
        if k == "num":
            return "n %d" % J._int(v.get("v"), 0)
        if k == "var":
            return "v %d" % self.var[v.get("name")] if v.get("name") in self.var else "n 0"
        if k == "hits":
            s = self.nm.switch(v.get("shot"))
            return "h %d" % s if s is not None else "n 0"
        if k in ("scored", "total", "secs_left", "balls", "player", "combo_chain"):
            return {"scored": "sc", "total": "tot", "secs_left": "sl", "balls": "b", "player": "p", "combo_chain": "cc"}[k]
        if k == "timer_left":
            t = self.timers.get(str(v.get("timer") or "").strip().lower())
            return "tl %d" % t if t is not None else "n 0"
        if k == "combo_steps":
            c = self.combo_at.get(str(v.get("combo") or "").strip().lower())
            return "cs %d" % c if c is not None else "n 0"
        if k == "menu_pick":
            mk = self.menus.get(str(v.get("menu") or "").strip().lower())
            return "pk %d" % mk if mk is not None else "n 0"
        if k == "video_result":                          # PAD-2369
            return "vres %d" % {"won": 0, "score": 1, "paid": 2}.get(v.get("what"), 0)
        if k == "setting":                               # PAD-2367
            st = self.nm.setting(v.get("key"))
            return "st %d" % st if st is not None else "n 0"
        if k == "all_played":
            return "ap"
        if k == "op":
            op = v.get("op") if v.get("op") in ARITH else "+"
            return "o %d %s %s" % (ARITH.index(op), self.val(v.get("a")), self.val(v.get("b")))
        return "n 0"

    def save_lamps(self):
        """The game's own ball save lights, for a block that names none."""
        return self.J.BS.inserts(self.lamp_names())

    def lamp_names(self):
        """The game's lamps' names, for its ball save light (PAD-2743)."""
        return sorted((self.port or {}).get("lamp_ids") or ())

    def cond(self, c):
        if not isinstance(c, dict):
            return "f"
        k = c.get("k")
        if k == "cmp":
            op = c.get("op") if c.get("op") in CMPS else ">="
            return "cmp %d %s %s" % (CMPS.index(op), self.val(c.get("a")), self.val(c.get("b")))
        if k in ("and", "or"):
            return "%s %s %s" % (k, self.cond(c.get("a")), self.cond(c.get("b")))
        if k == "not":
            return "not %s" % self.cond(c.get("a"))
        if k in ("running", "can_start", "lit"):
            return {"running": "run", "can_start": "can", "lit": "lit"}[k]
        if k == "stock":
            self.stock = True
            return "stock"
        if k == "video_playing":                         # PAD-2369
            return "vplay"
        if k == "ball_save_on":                          # PAD-2743
            return "saveon"
        if k == "drops" and c.get("state") in self.J.DR.STATES:          # PAD-2748
            sw = [(self.nm.switch(s), d) for s, d in self.J.DR.state_switches(self.port, c)]
            return "dst %d %d %s" % (self.J.DR.STATES[c["state"]][0], len(sw), " ".join("%d %d" % x for x in sw)) if sw else "f"
        if k == "played":
            g = self.nm.game_mode(c.get("mode"))
            return "pl %s" % g if g else "f"
        return "f"

    def has(self, b, key="value"):
        v = b.get(key)
        return ("1 %s" % self.val(v)) if isinstance(v, dict) else "0 n 0"

    #: PAD-2392: a watched build's block numbers, by id(block); None in everything a machine gets
    ids = None

    def watch(self):
        """Try it's build: an ``at <number>`` before each block, which the runtime says and can stop at -> how many."""
        blocks = bw().block_ids(self.prog)
        self.ids = {id(b): i for i, (_p, b) in enumerate(blocks)}
        return len(blocks)

    def body(self, lst, hat=None):
        out = []
        if self.ids is not None and hat is not None:
            out.append("at %d" % self.ids[id(hat)])
        for b in lst or []:
            s = self.stmt(b)
            if s:
                out += ["at %d" % self.ids[id(b)], s] if self.ids is not None else [s]
        return " ".join(["%d" % len(out)] + out)

    def show_table(self, b):
        """A Light show block's drawn show -> its table's number (the same ready-made or own-named show: one table)."""
        J = self.J
        key = J.show_key(b)
        if key is not None and key in self._fx_at:
            return self._fx_at[key]
        repeat, steps = J.show_table(b, self.prog)
        if not steps:
            return -1
        self.fx.append((repeat, steps))
        if key is not None:
            self._fx_at[key] = len(self.fx) - 1
        return len(self.fx) - 1

    def stmt(self, b):
        J, nm = self.J, self.nm
        op = (b or {}).get("op")
        if op in ("start_mode", "end_mode") and b.get("mode"):       # PAD-2240: another of your modes
            return "%s %s" % ("startn" if op == "start_mode" else "endn", text(b["mode"]))
        if op == "start_mode":
            return "startm"
        if op == "end_mode":
            return "endm"
        if op == "place_pass":
            return "pass"
        if op == "add_time":
            return "addt %s" % self.val(b.get("seconds"))
        if op == "set_time":
            return "%s %s" % ("setl" if b.get("at_least") else "sett", self.val(b.get("seconds")))
        if op == "multiball":
            return "mb %d %d" % (max(2, min(6, J._int(b.get("balls"), 2))), max(0, J._int(b.get("save"), 10)))
        if op == "ball_save" and J.BS.is_full(b):        # PAD-2743: ms but for the first; its lamps; how many, 0: all
            f = J.BS.filled(b)
            lamps = [] if f["insert"] == "none" else [f["insert"]] if f["insert"] else self.save_lamps()
            ids = [i for i in map(nm.lamp_id, lamps) if i is not None]
            return " ".join(str(v) for v in ["saver", f["seconds"], f["flash_ms"], f["grace_ms"], int(f["launch"] == "manual"),
                                             int(f["again"] == "keep"), f["max_saves"], len(ids)] + ids)
        if op == "ball_save_stop":
            return "saveoff"
        if op == "ball_save":
            return "save %d" % max(0, J._int(b.get("seconds"), 10))
        if op == "score":
            return "score %s" % self.val(b.get("points"))
        if op == "change" and b.get("var") in self.var and J.BC.as_set(b) is not None:   # PAD-2235: - * / as a Set
            return "set %d %s" % (self.var[b["var"]], self.val(J.BC.as_set(b)))
        if op in ("set", "change") and b.get("var") in self.var:
            return "%s %d %s" % ("set" if op == "set" else "chg", self.var[b["var"]],
                                 self.val(b.get("value" if op == "set" else "by")))
        if op == "if":
            return "if %s %s %s" % (self.cond(b.get("cond")), self.body(b.get("then")), self.body(b.get("else")))
        if op == "hold_ball":                           # PAD-2367, as jm_hold_ball / jm_game_sounds / jm_music_duck
            return "hold %d" % (0 if b.get("to") == "off" else 1)
        if op == "game_sounds":
            return "hear %d" % (0 if b.get("which") == "none" else 1)
        if op == "music_duck":
            return "duck %d" % max(0, min(100, J._int(b.get("keep"), 0)))
        if op == "jjp_sound":
            s = nm.sound(b.get("sound"))
            return "gsnd %d" % s if s is not None else ""
        if op in ("jjp_lamp", "light_mode", "jjp_lamp_fade", "jjp_lamp_off"):
            lamp = nm.lamp_id(b.get("lamp"))
            if lamp is None:
                return ""
            if op == "jjp_lamp_off":
                return "lampoff %d" % lamp
            if op == "jjp_lamp_fade":
                return "fade %d %d %d" % (lamp, lamp_rgb(b.get("color")), max(0, J._int(b.get("ms"), 500)))
            mode = blink_mode(J._int(b.get("blink"), 2 if op == "light_mode" else 0))
            rgb = lamp_rgb(b.get("color") or ("#ffd000" if op == "light_mode" else ""))
            if op == "jjp_lamp":
                return "lamp %d %d %d" % (lamp, rgb, mode)
            sw = nm.switch(b.get("shot"))
            return "light %d %d %d %d" % (sw, lamp, rgb, mode) if sw is not None else ""
        if op == "jjp_title" or (op == "hud_text" and b.get("which") == "title"):
            return "title %s %s" % (text(b.get("text")), self.has(b))
        if op == "jjp_coil":
            c = nm.coil_id(b.get("coil"))
            return "coil %d %d" % (c, max(0, J._int(b.get("ms"), 0))) if c is not None else ""
        if op == "drop":                                # PAD-2691
            up, units = J.DR.moves(self.port, b.get("what"), b.get("to")) or (0, ())
            units = [(nm.coil_id(c), down_is, [nm.switch(s) for s in sw]) for c, sw, down_is in units]
            return "drop %d %d %s" % (up, len(units), " ".join(
                "%d %d %d %s" % (c, down_is, len(sw), " ".join(str(s) for s in sw)) for c, down_is, sw in units)) if units else ""
        if op == "log" and b.get("what") == "data":     # PAD-2413: a condition is an If that writes yes or no
            v, W = b.get("value"), self.J.BWD
            if isinstance(v, dict) and v.get("k") in self.J.CONDS:
                called = W.log_name(b, W.COND_NAME_MAX)
                return "if %s 1 log %s 1 log %s" % (self.cond(v), text(called + " = yes"), text(called + " = no"))
            return "logn %s %s" % (text(W.log_name(b)), self.val(v))
        if op == "online_add":                          # PAD-2369
            return "onadd %s %s" % (text(str(b.get("count") or "").strip()), self.val(b.get("by")))
        if op == "flippers":
            return "flip %d" % (0 if b.get("to") == "off" else 1)
        if op == "log":
            return "log %s" % text(b.get("text"))
        if op == "unlight_mode":
            return "unlight"
        if op == "lights_off":
            return "alloff"
        if op == "light_show":
            ids = strip_lamps(b, nm)
            fx = J.FX.get(b.get("fx"), 2)
            return "show %d %d %d %d %d %d %d%s" % (
                max(0, min(SHOWS - 1, J._int(b.get("strip"), 0))), fx, lamp_rgb(b.get("color")),
                lamp_rgb(b.get("color2") or "#000000"), max(50, J._int(b.get("ms"), 1000)),
                max(1, J._int(b.get("size"), 3)), len(ids), "".join(" %d" % i for i in ids))
        if op == "light_show_off":
            return "showoff %d" % max(0, min(SHOWS - 1, J._int(b.get("strip"), 0)))
        if op == "set_hits":
            s = nm.switch(b.get("shot"))
            return "sethits %d %s" % (s, self.val(b.get("value"))) if s is not None else ""
        if op in ("timer_start", "timer_stop"):
            t = self.timers.get(str(b.get("timer") or "").strip().lower())
            if t is None:
                return ""
            return "tstart %d %s" % (t, self.val(b.get("ms"))) if op == "timer_start" else "tstop %d" % t
        if op == "words":
            return "words %s %s %d" % (text(b.get("text")), self.has(b), J._rgb(b.get("color") or "#ffffff"))
        if op == "hud_text":
            return "hud %s %s" % (text(b.get("text")), self.has(b))
        if op == "hud_counter":
            return "ctr %d %s %s" % (max(1, min(3, J._int(b.get("counter"), 1))), text(str(b.get("label") or "")[:24]),
                                     self.val(b.get("value")))
        if op == "hud_award":
            return "award %s %s %s %d" % (text(b.get("text")), self.has(b), text(b.get("sub")),
                                          1000 * max(1, min(10, J._int(b.get("seconds"), 2))))
        if op == "panel":
            return "panel %d" % (0 if b.get("show") == "off" else 1)
        if op == "show":
            t = self.show_table(b)
            return "fx %d" % t if t >= 0 else ""
        if op == "game_show":
            g = (self.port.get("game_shows") or {}).get(str(b.get("name") or ""))
            return "gshow %d" % g if g is not None else ""
        if op == "hud_gauge":
            return "gauge %d %d %s" % (J.gauge_pips(b), J._rgb(b.get("color") or J.GAUGE_COLOR), self.val(b.get("value")))
        if op == "hud_progress":
            return "prog %s" % self.val(b.get("value"))
        if op in ("menu_open", "menu_close"):
            mk = self.menus.get(str(b.get("menu") or "").strip().lower())
            return "%s %d" % ("mopen" if op == "menu_open" else "mclose", mk) if mk is not None else ""
        if op == "sound":
            f = self.file(b.get("sound"))
            return "snd %d" % f if f >= 0 else ""
        if op == "music":
            return "music %d" % self.file(b.get("bed")) if b.get("bed") else "music -1"
        if op == "clip":
            return "clip %d %d" % (self.file(b.get("clip")), 1 if b.get("where") == "loop" else 0)
        return ""

    def hat(self, h):
        J, nm = self.J, self.nm
        k = h.get("kind")
        w = WHEN.get(h.get("when"), 0)
        if k == "mode_start":
            return "start"
        if k == "mode_end":
            return "end"
        if k == "shot":
            s = nm.switch(h.get("shot"))
            return "shot %d %d" % (s, w) if s is not None else None
        if k == "any_shot":
            return "anyshot"
        if k == "switch":
            return "switch %d" % w
        if k == "every":
            sec = h.get("seconds")
            return "every %d" % (max(100, int(float(sec) * 1000)) if J._pos_num(sec) else 1000)
        if k == "seconds_left":
            return "left %d" % J._int(h.get("seconds"), 5)
        if k == "played":
            g = nm.game_mode(h.get("mode"))
            return "played %s %d" % (g, 1 if h.get("when") == "ended" else 0) if g else None
        if k == "game_mode":                            # PAD-2038: place t|m:<hex>
            n = place_of(h, self.port)
            return "place %s" % nm.game_mode(n) if n else None
        if k == "menu_pick":
            mk = self.menus.get(str(h.get("menu") or "").strip().lower())
            return "pick %d" % mk if mk is not None else None
        if k == "ball_end":
            return "ballend"
        if k == "drain":
            return "drain"
        if k == "ball_saved":                           # PAD-2743
            return "saved %d" % w
        if k == "drop_hit":                             # PAD-2789
            sw = [(nm.switch(s), d) for s, d in J.DR.hit_switches(self.port, h.get("what"))]
            return "dhit %d %d %s" % (w, len(sw), " ".join("%d %d" % x for x in sw)) if sw else None
        if k == "video_done":                           # PAD-2369
            return "vdone"
        if k == "var_changed":
            i = self.var.get(h.get("var"))
            return ("vchg %d %d %d %d" % (i, 1 if h.get("test") == "is" else 0, J._int(h.get("value"), 0), w)
                    if i is not None else None)
        if k == "timer_done":
            t = self.timers.get(str(h.get("timer") or "").strip().lower())
            return "timer %d" % t if t is not None else None
        if k == "combo":
            if h not in self.combos:
                return None
            steps = J.combo_steps(h)[:J.COMBO_STEPS_MAX]
            parts = []
            for alts in steps:
                ids = [nm.switch(a) for a in alts]
                ids = [i for i in ids if i is not None]
                parts.append(" ".join(["%d" % len(ids)] + ["%d" % i for i in ids]))
            ms = max(100, int(float(h.get("seconds")) * 1000)) if J._pos_num(h.get("seconds")) else 3000
            return "combo %d %d %d %d %s" % (self.combos.index(h), ms, w, len(steps), " ".join(parts))
        return None


def place_of(h, port):
    """PAD-2038: the game's mode a game-mode hat runs in the place of: by its name, else its number in the list."""
    ps = places(port)
    n = place_name(h)
    if n in ps:
        return n
    try:
        i = int(h.get("mode"))
    except (TypeError, ValueError):
        return None
    return ps[i] if 0 <= i < len(ps) and not n else None


def place_problems(prog):
    """PAD-2038: Spike 2's checks of a mode in the place of one of the game's own (block_modes.py, PAD-710/2005)."""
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


def _ops(lst):
    """Every statement's op in *lst*, inside Ifs too."""
    out = []
    for b in lst or []:
        out.append((b or {}).get("op"))
        out += _ops((b or {}).get("then")) + _ops((b or {}).get("else"))
    return out


def watch_line(count, key):
    """PAD-2392: a watched mode's own line: how many blocks it has, and the name of the file it says them in."""
    return "bwatch %d %s" % (count, key)


def watch_names(program):
    """PAD-2392: ``{"program", "paths", "vars", "timers"}`` of a watched build, as core.block_watch.Watch takes a
    mode: the names by the numbers the runtime gives them. And ``normalize``, what the program was read by."""
    J = jb()
    prog = J.flat(program)
    return {"normalize": J.normalize, "program": J.normalize(program), "paths": [p for p, _b in bw().block_ids(prog)],
            "vars": [v["name"] for v in prog["vars"][:VARS_MAX]],
            "timers": [t["name"] if isinstance(t, dict) else t for t in (prog.get("timers") or [])[:J.MAX_TIMERS]]}


def watch_fits(program, port):
    """PAD-2392: whether a watched mode's blocks still fit the runtime's room for a program."""
    return len(" ".join(cfg_lines(program, port, files_used(program), watch="w"))) // 2 <= CODE_MAX


def cfg_lines(program, port, files, slug="mode", watch=None):
    """The program -> padmodes.cfg's lines under its mode (*files*: its own, as files_used gives them, and copied
    beside the cfg as ``modes_<file>``; *slug*: the mode's, for its saved variables' keys, PAD-2133; *watch*: Try it's
    name for a watched mode, PAD-2392)."""
    J = jb()
    prog = J.flat(program)
    g = _Cfg(prog, port, files)
    out = [watch_line(g.watch(), watch)] if watch else []
    scripts = []
    for s in prog["scripts"][:SCRIPTS_MAX]:
        h = g.hat(s["hat"])
        if h:
            scripts.append("bs %s %s" % (h, g.body(s["do"], s["hat"])))
    if prog["vars"]:
        out.append("bvars %s" % " ".join("%d" % J.RESETS.index(v["reset"]) for v in prog["vars"][:VARS_MAX]))
        out += J.start_line(prog["vars"][:VARS_MAX])                                                 # PAD-2266
        out += ["bsave %d %s" % (i, k) for i, k, _all in J.saved_vars(prog, slug) if i < VARS_MAX]   # PAD-2133
    if prog.get("timers"):
        out.append("btimers %d" % min(J.MAX_TIMERS, len(prog["timers"])))
    out += ["bfile modes_%s" % f for f in files[:FILES_MAX]]
    if g.stock:
        gm = (port or {}).get("game_mode_addr") or {}
        out.append("bstock %s" % " ".join(g.nm.game_mode(n) for n in sorted(gm)))
    if g.nm.set:                                         # PAD-2367
        out.append("bset %s" % " ".join(text(k) for k in g.nm.set))
    out += _fx_lines(g, port)
    out += _menu_lines(prog, port)
    return out + scripts


def _fx_lines(g, port):
    """PAD-2036: the drawn shows' tables and the lamps they paint (only when a block runs one)."""
    if not g.fx:
        return []
    J = jb()
    out = []
    xy = (port or {}).get("lamp_xy") or {}
    placed, gi = [], []
    for name, at in sorted(xy.items(), key=lambda kv: g.nm.lamp_id(kv[0]) or 0):
        i = g.nm.lamp_id(name)
        if i is None:
            continue
        if is_gi(name):
            gi.append(i)
        else:
            placed.append("%d %d %d" % (i, int(at[0]), int(at[1])))
    for name, i in sorted(((port or {}).get("lamp_ids") or {}).items(), key=lambda kv: kv[1]):
        if is_gi(name) and i not in gi:
            gi.append(i)
    out.append("bxy %s" % " ".join(placed[:XY_LAMPS]))
    if gi:
        out.append("bgi %s" % " ".join("%d" % i for i in gi[:GI_LAMPS]))
    left = FX_STEPS_ALL
    for repeat, steps in g.fx[:FX_TABLES]:
        steps = steps[:max(0, min(J.sb().SHOW_STEPS, left))]
        left -= len(steps)
        parts = ["%d %d %d %d %d %d %d %d %d" % J.fx_row(st) for st in steps]
        out.append("bfx %d %d %s" % (repeat, len(parts), " ".join(parts)))
    return out


def _menu_lines(prog, port, buttons=None):
    """PAD-2036: the program's menus and the buttons that drive them (PAD-2369: a flippers block finds the flippers'
    drivers by those buttons too). *buttons*: the caller's own three (Spooky's, by their places in its name table)."""
    ms = prog.get("menus") or []
    if not ms and "flippers" not in [o for s in prog["scripts"] for o in _ops(s["do"])]:
        return []
    J = jb()
    out = ["bbuttons %s" % " ".join("%d" % (-1 if v is None else v) for v in buttons or menu_buttons(port))]
    for m in ms[:J.MENUS_MAX]:
        items = [i for i in m["items"] if i][:J.MENU_ITEMS_MAX] or ["OK"]
        out.append("bmenu %d %d %d %d %d %s %s" % (
            MENU_HOLDS.index(m["hold"]), min(m["default"], len(items)), m["seconds"], J._rgb(m["color"]), len(items),
            text(m["title"] or m["name"]), " ".join(text(i) for i in items)))
    return out
