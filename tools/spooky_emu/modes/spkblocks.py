"""Blocks modes on a Spooky game (PAD-2039): the Jersey Jack blocks program, played by PAD's Spooky runtimes.

The approach is PB's (tools/pb_modes/pbblocks.py, PAD-2035): a mode made of blocks is a ``.mode`` file (its settings:
start, scoring shots, seconds, sounds, lamps, screen) and beside it ``<the same name>.blocks.json``, the program the
Modes tab's Blocks editor makes (the format of ``pinball_decryptor/plugins/jjp/block_modes.py``). Nothing is compiled
on the user's PC: Build writes the program as compact lines into ``pad/modes/<mode>.blk`` beside its ``.mode``, and
the runtime's interpreter plays them inside the game. The lines are PB's (pbblocks.WORDS, the same words and the same
order), with two differences, because Spooky's runtimes name things where PB's numbers them:

    bsw <text> ...       the switches the program names, in order: a switch in a line is its place in this list
    blamp <text> ...     the lamps (LEDs) likewise
    bcoil <text> ...     the coils
    bgshow <text> ...    the game's own light shows, by what its player opens (PAD-2369)
    bsnd <text> ...      the game's own sounds
    bgm <text> ...       the game's own modes (When a game mode starts or ends, the player has played)
    bset <text> ...      the mode's own setting rows it reads, by key (PAD-2367)
    bfile <text>         one per file of the mode's own it plays, beside the .blk in pad/modes
    bvars <reset> ...    PB's, one per variable: 0 starts at 0 each time the mode starts, 1 kept between runs, 2 saved
                         on the machine (each player's), 3 saved for everyone (PAD-2133)
    bstart <number> ...  where each variable starts, in bvars' order; only when one is not 0 (PAD-2266)
    bsave <var> <key>    a saved variable's key in pad_saved.progress, beside pad_settings.cfg (PAD-2133)

and a lamp's colour is 0xRRGGBB, 8 bits a channel, with its flashes a second (0 steady) where PB has its lamp mode.
A text is ``'`` and the text, with space, %, ' and \\ percent-encoded (pbblocks.text).

Which blocks a game's palette offers is its runtime's (``ENGINE_HAS``): a runtime is offered blocks once its
interpreter plays them, and only those it plays.
"""
import importlib.util
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))     # tools/spooky_emu/modes -> the repo
SUFFIX = ".blocks.json"
BLK = ".blk"

_PB = []


def pb():
    """PB's blocks module (its compiler, checks and line words), loaded once by its path."""
    if not _PB:
        p = os.path.join(REPO, "tools", "pb_modes", "pbblocks.py")
        spec = importlib.util.spec_from_file_location("pad_pbblocks_for_spooky", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PB.append(mod)
    return _PB[0]


def jb():
    return pb().jb()


#: what each runtime's interpreter plays. P-ROC: padblocks_proc.py (PAD-2039).
_PROC = {
    "hats": ("mode_start", "mode_end", "shot", "any_shot", "switch", "every", "seconds_left", "played", "ball_end",
             "drain", "timer_done", "combo", "game_mode"),
    "ops": ("my", "place_pass", "start_mode", "light_mode", "unlight_mode", "end_mode", "add_time", "set_time", "multiball", "ball_save",
            "score", "set", "change", "set_hits", "timer_start", "timer_stop", "if", "words", "hud_text",
            "hud_counter", "hud_award", "jjp_title", "panel", "jjp_lamp", "jjp_lamp_fade", "jjp_lamp_off",
            "lights_off", "light_show", "light_show_off", "jjp_sound", "hold_ball", "game_sounds", "music_duck", "jjp_coil", "log", "sound", "music",
            "hud_progress"),
    "values": ("num", "var", "hits", "scored", "total", "secs_left", "balls", "player", "timer_left", "combo_chain",
               "combo_steps", "op", "setting", "all_played"),
    "conds": ("cmp", "and", "or", "not", "running", "can_start", "lit", "stock", "played"),
}
#: Unity: PadBlocks.cs; Godot (Looney Tunes): godot/pad_blocks.gd - the same words and moments as the P-ROC
#: interpreter (PAD-2039)
#: pinHeck (Jetsons, Domino's, Rob Zombie): pinheck/padblocks.c, in the game CPU's own flash.  It drops the two
#: blocks that play a file of the mode's own (sound, music): a pinHeck game plays only the sounds on its card, by
#: their three-letter names (jjp_sound), and its modes are flashed into the game program with no files beside them
#: and the two values (PAD-2367) it has nothing to read: no settings page, no game modes to have played; nor can it
#: hold the ball (the ejects are the game's own code) or change the dip under a callout (it never hears one end)
#: PAD-2369: it hears a variable change, and draws the gauge as a line of its text
_PINHECK = dict(_PROC, hats=_PROC["hats"] + ("var_changed", "ball_saved"),
                ops=tuple(o for o in _PROC["ops"] if o not in ("sound", "music", "hold_ball", "music_duck"))
                + ("hud_gauge", "ball_save_stop"), conds=_PROC["conds"] + ("ball_save_on",),
                values=tuple(v for v in _PROC["values"] if v not in ("setting", "all_played")))
#: PAD-2369: what padblocks_proc.py plays on top of those: variable changes, a video mode's result, online counts, menus,
#: the gauge, clips and the flippers; PAD-2691: drop targets (no pinHeck game has a coil for one, so padblocks.c has no word)
_PROC_MORE = {"hats": ("var_changed", "menu_pick", "video_done", "drop_hit"),          # PAD-2789: the last
              "ops": ("online_add", "menu_open", "menu_close", "hud_gauge", "clip", "flippers", "drop",
                      "show", "game_show"),
              "values": ("menu_pick", "video_result"), "conds": ("video_playing", "drops")}         # PAD-2748: the last
#: Unity and Godot: the same but "show": the games' lamps have no places in anything they carry
_UNITY_MORE = dict(_PROC_MORE, ops=tuple(o for o in _PROC_MORE["ops"] if o != "show"))
#: PAD-2743: the full ball save, its stop, When a ball is saved and "ball save is on".  Who launches a saved ball is
#: not among the options: these games launch it themselves, with nothing of theirs found that holds it back
SAVE_OPTS = {"proc": ("flash_ms", "grace_ms", "again", "max_saves", "insert"),
             "unity": ("flash_ms", "grace_ms", "launch", "again", "max_saves", "insert"),
             "godot": ("flash_ms", "grace_ms", "launch", "again", "max_saves", "insert"),
             "pinheck": ("flash_ms", "grace_ms", "again", "max_saves", "insert")}
_SAVER = {"hats": ("ball_saved",), "ops": ("ball_save_stop",), "values": (), "conds": ("ball_save_on",)}
ENGINE_HAS = {"proc": {k: _PROC[k] + _PROC_MORE[k] + _SAVER[k] for k in _PROC},
              "unity": {k: _PROC[k] + _UNITY_MORE[k] + _SAVER[k] for k in _PROC},
              "godot": {k: _PROC[k] + _UNITY_MORE[k] + _SAVER[k] for k in _PROC}, "pinheck": _PINHECK}
#: PAD-2133: the runtimes that keep a saved variable over power cycles, in pad_saved.progress.  pinHeck's game board
#: has no file system: there blk_lines writes a saved variable as kept (bvars 1, no bsave line, so padblocks.c reads
#: it as it always has) and it lasts until the machine is switched off (notes() says so)
SAVED_ENGINES = ("proc", "unity", "godot")
#: the runtimes that play blocks at all (New mode offers Blocks there)
ENGINES = tuple(ENGINE_HAS)
#: frameworks whose game keeps no running state for its own modes: Evil Dead's stay in its list all game and none
#: sets modeStarted (measured on the rig, PAD-2039), so "a game mode runs" and the played hats cannot be told there
NO_GAME_MODE_STATE = frozenset(("evil_dead",))
#: PAD-2042: the runtimes that hold off one of the game's own modes for a mode's When the game starts one of its
#: modes script (and Let the game's mode run), and for a mode's in_place_of.  Each looks at the one call the game
#: starts its modes with: P-ROC its mode queue's add() (padmodes_proc.py); Godot (Looney Tunes) its mode
#: controller's add() (pad_modes.gd); Unity Scooby-Doo's and Beetlejuice's Machine.append_message / prepend_message start_mode
#: and each claimed mode's own start() (their Skillshot starts itself on ball_start), and Texas Chainsaw's
#: pinballController.add_mode (detoured, unity/PadModes.cs).
PLACE_ENGINES = frozenset(("proc", "godot", "unity"))
#: the Unity frameworks with no such call: Halloween's and Ultraman's modes start themselves (a flag of their own);
#: Evil Dead's are all made at the game's start
PLACE_NOT_FRAMEWORKS = frozenset(("pinballController", "evil_dead"))


#: the game's modes nothing may take the place of, by framework: what the game needs them for
PLACE_NEVER = {"beetlejuice": {"skillshot_mode": "it launches the ball and starts the game's base modes"}}


def place_never(port, name):
    """Why nothing may take the place of this game's mode, or None (PAD-2042)."""
    own = ((port or {}).get("place_never") or {}).get(_key(name))       # PAD-2156: a port's own list (BoF)
    return own or PLACE_NEVER.get((port or {}).get("framework"), {}).get(_key(name))


def place_ok(port):
    """The game's runtime can take the place of one of its own modes (PAD-2042)."""
    return _engine(port) in PLACE_ENGINES and (port or {}).get("framework") not in PLACE_NOT_FRAMEWORKS
#: the interpreters' limits (each runtime keeps the same)
VARS_MAX, SCRIPTS_MAX, FILES_MAX, NAMES_MAX, CODE_MAX = 32, 64, 16, 128, 16384


def _engine(port):
    return str((port or {}).get("engine") or "unity")


def plays_blocks(port):
    """The game's runtime plays modes made of blocks."""
    return _engine(port) in ENGINE_HAS


def menu_buttons(port):
    """PAD-2369: the switches a menu is driven with (left, right, Action: the launch button, else Start), or None."""
    by = {_key(n if isinstance(n, str) else (n or {}).get("name")): n if isinstance(n, str) else (n or {}).get("name")
          for n in (port or {}).get("switches") or ()}
    got = [next((by[k] for k in want if k in by), None) for want in (
        ("flipperlwl", "left_flipper_button", "leftflipper", "flipper_button_ll"), ("flipperlwr", "right_flipper_button", "rightflipper", "flipper_button_lr"),
        ("launchball", "launchballbutton", "launchbutton", "launch_button", "actionbutton", "action_button", "action", "launch", "startbutton", "start"))]
    return None if None in got else got


def text_screen(port):
    """PAD-2369: the game's screen is another program's, which takes a mode's words but no clips (Alice Cooper)."""
    return (port or {}).get("screen") == "unity_player"


def _without(out, **gone):
    for k, names in gone.items():
        out[k] = [x for x in out[k] if x not in names]


def catalogue(port):
    """{hats, ops, values, conds}: the blocks this game's palette offers (its runtime plays them, the game has what
    they need)."""
    has = ENGINE_HAS.get(_engine(port))
    if not has:
        return {"hats": [], "ops": [], "values": [], "conds": []}
    out = {k: list(v) for k, v in has.items()}
    port = port or {}
    if not port.get("game_modes") or port.get("framework") in NO_GAME_MODE_STATE:
        out["hats"] = [h for h in out["hats"] if h != "played"]
        out["conds"] = [c for c in out["conds"] if c not in ("played", "stock")]
        out["values"] = [v for v in out["values"] if v != "all_played"]          # PAD-2367
    if not port.get("game_modes") or not place_ok(port):
        out["hats"] = [h for h in out["hats"] if h != "game_mode"]
        out["ops"] = [o for o in out["ops"] if o != "place_pass"]
    if not port.get("coils") and not port.get("coil_holds"):
        out["ops"] = [o for o in out["ops"] if o != "jjp_coil"]
    if not jb().DR.drops(port):                                                  # PAD-2691
        _without(out, ops=("drop",), hats=("drop_hit",), conds=("drops",))           # PAD-2789, PAD-2748
    if not port.get("lamps"):
        out["ops"] = [o for o in out["ops"] if o not in ("jjp_lamp", "jjp_lamp_fade", "jjp_lamp_off", "lights_off",
                                                        "light_show", "light_show_off", "light_mode",
                                                        "unlight_mode")]
        out["conds"] = [c for c in out["conds"] if c != "lit"]
    if not port.get("lamp_xy"):                                                  # PAD-2369
        _without(out, ops=("show",))
    if not port.get("game_shows"):
        _without(out, ops=("game_show",))
    if menu_buttons(port) is None:                                               # PAD-2369
        _without(out, hats=("menu_pick",), ops=("menu_open", "menu_close"), values=("menu_pick",))
    if not port.get("switches") or text_screen(port):
        _without(out, ops=("clip",))
    if not port.get("switches") or not video_ok(port):
        _without(out, hats=("video_done",), values=("video_result",), conds=("video_playing",))
    return out


#: PAD-1675: the runtimes that play a video mode (libpadvm.so, the engine drawn in software): engine -> the builds of
#: it whose glue gives the play its buttons, the flippers and the ball hold (Unity: the runtime_dll folder). The plan's
#: verdict table (docs/plans/video_mode_maker.md) says why the others do not.
VIDEO_RUNTIMES = {"unity": ("scooby_doo", "beetlejuice", "evil_dead", "texas_chainsaw", "halloween_78", "ultraman"),
                  "proc": ("proc",), "godot": ("godot",),
                  # PAD-2037: Pinball Brothers, its rules' modes (tools/padvm/pbmodes.h) start one in padvm_pbio.so
                  "freewpc": ("freewpc",)}


def video_ok(port):
    """PAD-1675: True when *port*'s runtime plays video modes (:data:`VIDEO_RUNTIMES`)."""
    if not port or text_screen(port):                          # Alice Cooper: its screen is another program's
        return False
    if "video_mode" in (port.get("keys_not_here") or ()):      # PAD-2516: Bon Jovi, on the Godot runtime without them
        return False
    eng = port.get("engine") or "unity"
    build = (port.get("runtime_dll") or "").replace("\\", "/").split("/")[0] if eng == "unity" else eng
    return build in VIDEO_RUNTIMES.get(eng, ())


# ============================================================================ names -> places in the name tables
def _key(name):
    return "_".join(str(name or "").split()).lower()


class _Names(object):
    """The port's names, each kind a table filled in the order the program uses them (a line holds the place)."""

    def __init__(self, port):
        port = port or {}
        self.port = port
        self.known = {
            "sw": {_key(n): n for n in port.get("switches") or ()},
            "lamp": {_key(n): n for n in port.get("lamps") or ()},
            "coil": {_key(n): n for n in list(port.get("coils") or ()) + list(port.get("coil_holds") or ())},
            "snd": {_key(n): n for n in port.get("sounds") or ()},
            "gm": {_key(n): n for n in port.get("game_modes") or ()},
            "gs": {_key(n): f for n, f in (port.get("game_shows") or {}).items()},      # PAD-2369
        }
        self.holds = {_key(c) for c in port.get("coil_holds") or ()}
        self.used = {k: [] for k in self.known}
        self.used["set"] = []                             # PAD-2367: setting keys, the mode's own words

    def _at(self, kind, name):
        n = self.known[kind].get(_key(name))
        if n is None:
            return None
        lst = self.used[kind]
        if n not in lst:
            lst.append(n)
        return lst.index(n)

    def switch(self, n):
        return self._at("sw", n)

    def lamp_id(self, n):
        return self._at("lamp", n)

    def coil_id(self, n):
        return self._at("coil", n)

    def sound(self, n):
        return self._at("snd", n)

    def game_show(self, n):
        return self._at("gs", n)

    def game_mode(self, n):
        i = self._at("gm", str(n or "").strip())
        return None if i is None else "%d" % i

    def setting(self, key):
        return pb().place_in(self.used["set"], key)

    def lines(self):
        t = pb().text
        word = {"sw": "bsw", "lamp": "blamp", "coil": "bcoil", "snd": "bsnd", "gm": "bgm", "set": "bset", "gs": "bgshow"}
        return ["%s %s" % (word[k], " ".join(t(n) for n in self.used[k]))
                for k in ("sw", "lamp", "coil", "snd", "gm", "set", "gs")
                if self.used[k]]


def lamp_rgb(c):
    """#rrggbb -> 0xRRGGBB (8 bits a channel)."""
    return jb()._rgb(c)


def strip_lamps(b, names):
    """A light show's lamps: its pattern ("TOUR_%d", first to last) or one lamp's name -> their places."""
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
    return out[:pb().STRIP_LAMPS]


def _cfg_class():
    P = pb()

    class _Cfg(P._Cfg):
        """PB's compiler with Spooky's names and colours."""

        def __init__(self, prog, port, files):
            P._Cfg.__init__(self, prog, port, files)
            self.nm = _Names(port)

        def save_lamps(self):
            """By their names; pinHeck's lamps have only numbers, so its ports say which (PAD-2743)."""
            return list(self.port.get("save_lamps") or P._Cfg.save_lamps(self))

        def lamp_names(self):
            return list(self.port.get("lamps") or ())

        def hat(self, h):
            if (h or {}).get("kind") == "game_mode":        # PAD-2042: place <the game's mode in the bgm table>
                g = self.nm.game_mode(place_mode(h, self.port))
                return "place %s" % g if g is not None else None
            return P._Cfg.hat(self, h)

        def stmt(self, b):
            J, nm, op = self.J, self.nm, (b or {}).get("op")
            if op in ("jjp_lamp", "light_mode", "jjp_lamp_fade"):
                lamp = nm.lamp_id(b.get("lamp"))
                if lamp is None:
                    return ""
                if op == "jjp_lamp_fade":
                    return "fade %d %d %d" % (lamp, lamp_rgb(b.get("color")), max(0, J._int(b.get("ms"), 500)))
                blink = max(0, min(10, J._int(b.get("blink"), 2 if op == "light_mode" else 0)))
                rgb = lamp_rgb(b.get("color") or ("#ffd000" if op == "light_mode" else ""))
                if op == "jjp_lamp":
                    return "lamp %d %d %d" % (lamp, rgb, blink)
                sw = nm.switch(b.get("shot"))
                return "light %d %d %d %d" % (sw, lamp, rgb, blink) if sw is not None else ""
            if op == "light_show":
                ids = strip_lamps(b, nm)
                return "show %d %d %d %d %d %d %d%s" % (
                    max(0, min(P.SHOWS - 1, J._int(b.get("strip"), 0))), J.FX.get(b.get("fx"), 2),
                    lamp_rgb(b.get("color")), lamp_rgb(b.get("color2") or "#000000"),
                    max(50, J._int(b.get("ms"), 1000)), max(1, J._int(b.get("size"), 3)), len(ids),
                    "".join(" %d" % i for i in ids))
            if op == "game_show":                   # PAD-2369: the game's own player opens it by its file
                s = nm.game_show(b.get("name"))
                return "gshow %d" % s if s is not None else ""
            if op == "jjp_sound":
                s = nm.sound(b.get("sound"))
                return "gsnd %d" % s if s is not None else ""
            return P._Cfg.stmt(self, b)

    return _Cfg


def place_mode(h, port):
    """PAD-2042: the game's mode a When the game starts one of its modes hat names: by its name, else its number
    in the port's list."""
    n = str((h or {}).get("name") or "").strip()
    if n:
        return n
    gm = list((port or {}).get("game_modes") or ())
    try:
        i = int((h or {}).get("mode"))
    except (TypeError, ValueError):
        return str((h or {}).get("mode") or "").strip() or None
    return gm[i] if 0 <= i < len(gm) else None


def files_used(program):
    return pb().files_used(program)


def starts_itself(program):
    return pb().starts_itself(program)


def modes_started(program):
    """PAD-2240: the modes (file names, no .mode) its Start the mode blocks start."""
    return pb().modes_started(program)


#: the game's modes that are machinery, not features: always running, or every ball (by class name)
_NOT_FEATURE = re.compile(
    r"(?i)(controller|control|monitor|util|attract|trough|tilt|broadcast|^base|coin|replay|debug|display|light|^gi"
    r"|speaker|sfx|audio|score|menu|bonus|match|ballsave|ballsearch|selector|popup|subcast|facts|highscore|^eob"
    r"|launcher|^sling|^spinner|lanesave|playfield|shaker|knocker|co-?op|^ship$|^portal$|antigravity|meeseeksbox"
    r"|flipper|droptarget|orbit|combo|topper|tcp|status|skillshot|mystery)")


def stock_modes(port):
    """The game's own feature modes (its adventures, multiballs, hurry-ups): "a game mode of its own runs"."""
    port = port or {}
    # Looney Tunes (Godot) reports each mode's [type, priority]: type 3 runs for a while (its features), 0 and 1
    # the whole game (mech controllers, taz, anvil ...); 9500 and up are the service menu's, *_tool too
    types = port.get("game_mode_types") if _engine(port) == "godot" else None
    out = []
    for g in port.get("game_modes") or ():
        if _NOT_FEATURE.search(g):
            continue
        if types is not None:
            t = types.get(g) or ()
            if len(t) < 2 or t[0] != 3 or t[1] >= 9500 or g.endswith("_tool"):
                continue
        out.append(g)
    return out


def mode_slug(fn):
    """PAD-2133: a mode's slug, for its saved variables' keys: its file's name (``1_spin.mode`` -> ``1_spin``), as
    mkpbmodes.mode_slug."""
    f = os.path.basename(fn or "mode")
    return f[:-5] if f.endswith(".mode") else f


def uses_saved(program):
    """PAD-2133: whether the program keeps a variable on the machine over games (the Saved Progress row)."""
    return jb().uses_saved(program)


def notes(program, port):
    """What is worth knowing about the program on this game but does not stop a build."""
    out = []
    if uses_saved(program) and _engine(port) not in SAVED_ENGINES:     # parity: pinHeck's board has no file system
        out.append("On %s a saved variable is kept only until the machine is switched off: the game has no "
                   "storage for it." % (port or {}).get("title", "this game"))
    return out


def blk_lines(program, port, slug="mode", watch=None):
    """The program -> the lines of its mode's .blk (its own files go beside it in pad/modes, by their own names;
    *slug*: the mode's, for its saved variables' keys, PAD-2133; *watch*: Try it's name for a watched mode,
    PAD-2392)."""
    P, J = pb(), jb()
    prog = J.flat(program)
    files = files_used(prog)[:FILES_MAX]
    g = _cfg_class()(prog, port, files)
    watched = [P.watch_line(g.watch(), watch)] if watch else []
    scripts = []
    for s in prog["scripts"][:SCRIPTS_MAX]:
        h = g.hat(s["hat"])
        if h:
            scripts.append("bs %s %s" % (h, g.body(s["do"], s["hat"])))
    out = ["# PAD-2039 blocks, read by the runtime's interpreter (tools/spooky_emu/modes/spkblocks.py)"]
    out += watched
    if prog["vars"]:
        if _engine(port) in SAVED_ENGINES:        # PAD-2133: 2 saved, 3 saved for everyone, and their keys
            out.append("bvars %s" % " ".join("%d" % J.RESETS.index(v["reset"]) for v in prog["vars"][:VARS_MAX]))
            out += ["bsave %d %s" % (i, k) for i, k, _all in J.saved_vars(prog, slug) if i < VARS_MAX]
        else:                                     # parity: pinHeck has no file system: a saved variable is kept
            out.append("bvars %s" % " ".join("0" if v["reset"] == "mode" else "1" for v in prog["vars"][:VARS_MAX]))
        out += J.start_line(prog["vars"][:VARS_MAX])                                  # PAD-2266
    if prog.get("timers"):
        out.append("btimers %d" % min(J.MAX_TIMERS, len(prog["timers"])))
    out += ["bfile %s" % P.text(f) for f in files]
    if g.stock:                       # "a game mode of its own runs": the game's feature modes
        ids = [g.nm.game_mode(n) for n in stock_modes(port)]
        out.append("bstock %s" % " ".join(i for i in ids if i is not None))
    menus = []
    if prog.get("menus") and "menu_open" in catalogue(port)["ops"]:              # PAD-2369
        menus = P._menu_lines(prog, port, [g.nm.switch(n) for n in menu_buttons(port)])
    out += g.nm.lines()
    return out + _fx_lines(g, port) + menus + scripts


#: a drawn show's own lines: the lamps' places, no blocks (they take none of a program's room)
_FX_LINES = ("bxy ", "bgi ", "bfx ")


def _fx_lines(g, port):
    """PAD-2369: the drawn light shows (only when a block runs one): the lamps by name with their places, the general
    lighting, a line a show."""
    if not g.fx:
        return []
    P, J = pb(), jb()
    gi = list(port.get("lamp_gi") or ())
    xy = sorted((n, at) for n, at in (port.get("lamp_xy") or {}).items() if n not in gi)
    out = ["bxy %s" % " ".join("%d %d %s" % (at[0], at[1], P.text(n)) for n, at in xy[:P.XY_LAMPS])]
    if gi:
        out.append("bgi %s" % " ".join(P.text(n) for n in gi[:P.GI_LAMPS]))
    left = P.FX_STEPS_ALL
    for repeat, steps in g.fx[:P.FX_TABLES]:
        steps = steps[:max(0, min(J.sb().SHOW_STEPS, left))]
        left -= len(steps)
        out.append("bfx %d %d %s" % (repeat, len(steps), " ".join(" ".join("%d" % v for v in J.fx_row(st))
                                                                  for st in steps)))
    return out


def blk_text(program, port, slug="mode", watch=None):
    return "\n".join(blk_lines(program, port, slug, watch)) + "\n"


def watch_fits(program, port):
    """PAD-2392: whether a watched mode's blocks still fit the runtime's room for a program."""
    return sum(len(x) for x in blk_lines(program, port, watch="w") if not x.startswith(_FX_LINES)) <= CODE_MAX


def watch_names(program):
    return pb().watch_names(program)


def problems(program, names, port, marks=None):
    """What stops this program playing on the game as it says: the Jersey Jack checks, then the runtime's."""
    J = jb()
    return J.MY.problems(J.normalize(program), lambda p, m: _problems(p, names, port, m), marks)


def _problems(program, names, port, marks):
    """:func:`problems` of a program with no block of the user's own left in it (PAD-2711)."""
    P, J = pb(), jb()
    prog = J.normalize(program)
    names = dict(names or {}, drops=J.DR.choices(port))                          # PAD-2691
    cat = catalogue(port)
    title = (port or {}).get("title", "this game")
    if not plays_blocks(port):
        return ["%s's runtime does not play modes made of blocks yet." % title]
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
        if h["kind"] == "game_mode" and "game_mode" in cat["hats"]:     # PAD-2042
            n = place_mode(h, port)
            if n and nm.game_mode(n) is None:
                out.append("%s: %s is not one of %s's own modes" % (where, n, title))
            elif n and place_never(port, n):
                out.append("%s: nothing can take the place of %s's %s: %s." % (where, title, n, place_never(port, n)))
            elif n and n.lower() in placed:
                out.append("%s: another script already runs in the place of the game's %s. Use one script for "
                           "each of the game's modes." % (where, n))
            elif n:
                placed.add(n.lower())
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
                c = _key(b.get("coil"))
                if c and c not in nm.holds:
                    out.append("%s: %s can only fire %s, not hold it: set its time to 0" % (where, title, b.get("coil")))
                elif not P.HOLD_MS[0] <= J._int(b.get("ms"), 0) <= P.HOLD_MS[1]:
                    out.append("%s: a coil is held %d to %d ms" % (where, P.HOLD_MS[0], P.HOLD_MS[1]))
            if op == "light_show":
                if J._int(b.get("strip"), 0) not in range(P.SHOWS):
                    out.append("%s: the light show number is 1 to %d" % (where, P.SHOWS))
                elif b.get("lamps") and not strip_lamps(b, nm):
                    out.append("%s: the light show's lamps are not on %s" % (where, title))
            if op == "hud_progress" and not isinstance(b.get("value"), dict):
                out.append("%s: Show on the panel has an empty slot" % where)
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
    try:
        lines = blk_lines(prog, port)
        if sum(len(x) for x in lines if not x.startswith(_FX_LINES)) > CODE_MAX:
            out.append("The program is too big for the game's runtime: split it into two modes.")
        if any(len(x.split()) - 1 > NAMES_MAX for x in lines if x.split()[0] in ("bsw", "blamp", "bcoil", "bsnd")):
            out.append("A mode's blocks name up to %d switches, lamps, coils or sounds of each kind." % NAMES_MAX)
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
