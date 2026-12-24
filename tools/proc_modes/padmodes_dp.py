"""padmodes_dp.py - PAD's custom modes in Dutch Pinball's The Big Lebowski (PAD-2155).

The Big Lebowski is a frozen Python 2.7 program on Dutch Pinball's own `dp` framework: procgame's design under other
names (dp.main.Main, dp.mode.Mode, a mode queue, switch handlers that answer SWITCH_STOP). So the shared mode runtime,
padmodes_proc.py (Spooky's and American Pinball's), runs here too: its PadRuntime is made over dp.mode.Mode, and the
game is handed to it through DpGame, which gives it the few names procgame has and dp has not (score() with a
number, sound).

HOW IT GETS INTO THE GAME. tools/padvm/padvm_py.so (LD_PRELOAD) runs padvm_proc.py from $PADVM_DIR in each of the
game's two processes; padvm_proc.py calls install() here when this file is beside it. On the machine that folder is
the Multi-boot update's pad/vm (tools/dp_emu/mkdpmulti.py --modes), on the rig $DP_RIG/vm (run_game.sh PADMODES_DIR):

    pad/padvm_py.so
    pad/vm/padvm_proc.py  padmodes_dp.py  padmodes_proc.py  padvideo_proc.py  padblocks_proc.py
    pad/vm/modes/title.cfg  pad/vm/modes/*.mode  (and the modes' own sound and picture files)

  THE RULES' PROCESS (MainProcess): at the game's first tick (dp.main.Main.tick) the mode files are read and
  PadRuntime goes into the game's mode queue. The game's reset (at boot and after every game) empties the queue, so it
  goes back in after each. The game's events reach it from the game's own calls: start_game (evt_game_starting),
  ball_starting (evt_ball_starting), ball_ended (evt_ball_ending), game_ended (evt_game_ending) and the tilt mode's
  tilt() (evt_tilt).
  Points go through the game's own Main.score(ScoringEntry): the player's score goes up by the entry's points, no
  rounding, no playfield multiplier (an entry of ours has none); the Dude Abides total counts them too, as the game's
  own do. While the game plays its bowling mode, Main.score() scores nothing but the bowling challenge, ours neither.
  Sounds: the game's sound keys, played by its SoundController (dp's Mode.sound), muted when the game is.
  The panel: a dp layer of ours (the game's own fonts, TextLayers in a GroupedLayer) as PadRuntime's layer: the
  game's DisplayController draws it over its modes', on the colour DMD, as it draws every mode's.
  The settings page, the practice menu, co-op's result, colour-blind inserts, spoken scores and competition are the
  shared runtime's own (PAD-2357): this file gives them the game's ball save, voice volume, high score entry and
  drawing. A folder with only a title.cfg that asks for one of them runs too.
  THE SCREEN'S PROCESS: nothing; it only shows what the rules' process drew.

Log: PAD_MODES_LOG, else padmodes.log beside this file. PADMODES_PORT=<file>: the port report (switches, lamps, coils,
sounds, fonts, the game's modes, the display, the measured points scale). Never into the game: every step is guarded.
"""
import json
import os
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
#: above the game's modes (its own go up to a few thousand), below a video mode of padvm's (100000)
PRIORITY = 90000
_state = {"pid": None, "pm": None, "rt": None, "failed": False, "proto": None, "main": None}


def _pm():
    """padmodes_proc.py beside this file (it finds padvideo_proc / padblocks_proc beside itself)."""
    if _state["pm"] is None:
        m = sys.modules.get("padmodes_proc")
        if m is None:
            import imp
            m = imp.load_source("padmodes_proc", os.path.join(_HERE, "padmodes_proc.py"))
        _state["pm"] = m
    return _state["pm"]


def log(msg):
    _pm().log(msg)


def install():
    """Once per process (padvm_proc.py runs again in the screen's forked process)."""
    if _state["pid"] == os.getpid():
        return
    _state["pid"] = os.getpid()
    import multiprocessing
    if multiprocessing.current_process().name != "MainProcess":
        return                  # the screen's process shows what the rules' process drew
    if not os.path.isdir(os.path.join(_HERE, "modes")) and not os.environ.get("PADMODES_PORT"):
        return
    import dp.main
    cls = dp.main.Main
    orig = cls.tick

    def tick(self, *a, **k):
        r = orig(self, *a, **k)
        if _state["rt"] is None and not _state["failed"]:
            try:
                _join(self)
            except Exception:
                _state["failed"] = True
                log("the modes failed, the game runs stock: %s" % traceback.format_exc())
        elif _state["rt"] and not _state.get("loaded"):
            try:    # the game loads its assets (Preloader) before attract: say once when that is over
                if not any(type(m).__name__ == "Preloader" for m in self.modes):
                    _state["loaded"] = True
                    log("the game has loaded (no Preloader in its mode queue)")
            except Exception:
                _state["loaded"] = True
        return r
    cls.tick = tick
    log("loaded: PadModes runtime (dp) from %s, pid %d: the modes join at the game's first tick" % (_HERE, os.getpid()))


# ================================================================================================ the game, as procgame
class DpSound(object):
    """game.sound as padmodes_proc.py plays it: the game's SoundController (sounds: key -> [pygame Sound])."""

    @staticmethod
    def _sc():
        import dp
        return dp.SoundController.instance

    @property
    def sounds(self):
        return getattr(self._sc(), "sounds", None) or {}

    def play(self, key):
        import dp
        if getattr(dp.Main.instance, "mute", False):
            log("sound %s: the game is muted (Main.mute), not played" % key)
            return None
        ch = self._sc().play(key)
        log("sound %s: SoundController.play -> %s" % (key, "a channel" if ch is not None else "None"))
        return ch

    def register_sound(self, key, path, is_voice=False):
        self._sc().register_sound(key, path, False)


class DpGame(object):
    """dp.main.Main as procgame's GameController: every name of the game's, and score(points), sound, game_tilted."""

    def __init__(self, main):
        object.__setattr__(self, "main", main)
        object.__setattr__(self, "sound", DpSound())
        object.__setattr__(self, "ball_save", DpBallSave())

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "main"), name)

    def __setattr__(self, name, value):
        setattr(self.main, name, value)

    def current_player(self):
        return self.main.current_player()

    @property
    def ball(self):
        """The ball in play, 0 in attract (the settings page opens only then)."""
        b = getattr(self.main, "ball", None)
        if b is None:
            p = self.main.current_player()
            b = getattr(p, "ball", None) if p is not None else 0
            if b is None:
                b = 1 if p is not None else 0
        return b

    @property
    def game_tilted(self):
        t = _tilt_mode()
        return bool(getattr(t, "tilted", False)) if t is not None else False

    def enable_ball_saver(self, num_balls_to_save=1, time=0, now=True, allow_multiple_saves=False):
        """The game's own ball save, for *time* seconds: it saves every ball that drains in them."""
        self.ball_save._bs().enable(time)

    def score(self, points):
        """The game's own score call: Main.score(ScoringEntry)."""
        e = _entry(int(points))
        if e is None:
            p = self.main.current_player()
            if p is not None:
                p.score += int(points)
            return None
        return self.main.score(e)


def _entry(points):
    """A ScoringEntry of ours: the category and type of one of the game's own (game.scoring.Scoring)."""
    S = sys.modules.get("game.scoring")
    if S is None:
        return None
    if _state["proto"] is None:
        for k in sorted(dir(S.Scoring)):
            v = getattr(S.Scoring, k, None)
            if isinstance(v, S.ScoringEntry):
                _state["proto"] = v
                break
    p = _state["proto"]
    if p is None:
        return None
    return S.ScoringEntry("PAD custom mode", points, getattr(p, "category", None), getattr(p, "type", None))


def _voice_volume():
    """The game's own voice volume (0-1, the operator's setting) for the spoken scores; 0 while the game is muted."""
    import dp
    if getattr(dp.Main.instance, "mute", False):
        return 0.0
    return dp.SoundController.instance.get_voice_volume()


def _entering_initials():
    """The game's high score entry is up."""
    m = sys.modules.get("game.modes.highscore.highscore_manager") or sys.modules.get("game.modes.highscore")
    inst = getattr(getattr(m, "HighscoreManager", None), "instance", None)
    return bool(getattr(inst, "is_active", False))


class DpBallSave(object):
    """game.ball_save as padmodes_proc.py asks it: the game's BallSave mode."""

    @staticmethod
    def _bs():
        return sys.modules["game.modes.ballsave"].BallSave.instance

    def is_active(self):
        return bool(self._bs().is_active)

    def time_remaining(self):
        return self._bs().time_left()

    def disable(self):
        self._bs().disable()


def _tilt_mode():
    t = sys.modules.get("game.modes.tilt")
    return getattr(getattr(t, "Tilt", None), "instance", None) if t is not None else None


# ================================================================================================ the runtime
def _base():
    import dp.mode

    class DpMode(dp.mode.Mode):
        """AdvancedMode's constructor over dp's Mode (priority, not an in-game mode, kept on tilt)."""
        Game = "Game"

        def __init__(self, game=None, priority=PRIORITY, mode_type=None):
            self.game = game
            dp.mode.Mode.__init__(self, priority, False, False)
    return DpMode


def make_runtime(game, modes, title, port=""):
    pm = _pm()

    class DpRuntime(pm._runtime_class(_base())):
        def __init__(self, *a, **k):
            self.dp_panel = None
            super(DpRuntime, self).__init__(*a, **k)

        def mode_started(self):
            log("PadRuntime is in the game's mode queue (priority %d)" % self.priority)

        def mode_stopped(self, status=None):
            self.pad_stop_all("the game's modes were cleared (%s)" % (status,))

        def pad_draw(self, timer_only=False):
            try:
                self.layer = dp_panel(self)
            except Exception:
                log("panel failed: %s" % traceback.format_exc())
                self.layer = None

        def pr_flippers_on(self):
            """Nothing: the game turns its flippers on itself as a ball starts, and leaves them as they are when a
            game ends."""

        def write_port(self, scored=None):
            try:
                p = port_report(self.game)
                if scored is not None:
                    p["points_scale_measured"] = {"asked": 1000, "scored": scored, "multiplier": 1,
                                                  "score_call": "game.main.Main.score(game.scoring.ScoringEntry)"}
                with open(self.port_path, "w") as f:
                    json.dump(p, f, indent=1, sort_keys=True)
                log("port report written to %s: %d switches, %d lamps, %d coils, %d sounds, %d game modes, %d fonts%s"
                    % (self.port_path, len(p["switches"]), len(p["lamps"]), len(p["coils"]), len(p["sounds"]),
                       len(p["game_modes"]), len(p["fonts"]), (", points scale %r" % scored) if scored is not None else ""))
            except Exception:
                log("port report failed: %s" % traceback.format_exc())
    return DpRuntime(game, modes, title, port)


def _join(main):
    pm = _pm()
    _state["main"] = main
    g = DpGame(main)
    pm._state["game"] = g
    modes, title = pm.load_modes(g, pm.MODE_DIR)
    try:
        _stock(g, main)
    except Exception:
        log("the .stock files failed, the game's own modes run as they are: %s" % traceback.format_exc())
    # as padmodes_proc.join: the levels first, access before any row's save writes back
    pm.load_levels(title, pm.MODE_DIR)              # PAD-2130: handicap and difficulty
    pm.load_access(title, pm.MODE_DIR)              # PAD-2357: colour-blind inserts and spoken scores
    pm.load_coop(title)                             # PAD-2357: co-op and teams
    pm.load_comp(title)                             # PAD-2357: competition
    pm.load_idle(title)                             # PAD-2164: the Inactivity Pauses Timers row, before the runtime
    pm.load_practice(title)                         # PAD-2357: practice games
    pm.ACCESS["volume"] = _voice_volume
    pm._state["initials"] = _entering_initials
    try:
        pm.hook_leds(g)
    except Exception:
        log("colour-blind inserts: off, the LEDs would not take it: %s" % traceback.format_exc())
    port = os.environ.get("PADMODES_PORT", "")
    fd = pm.make_feed(pm.MODE_DIR)
    page = pm.page_wanted()
    if not modes and not port and fd is None and not page:
        _state["rt"] = False
        log("no custom modes, no settings and no port report asked for: the game runs stock")
        return
    rt = make_runtime(g, modes, title, port)
    _state["rt"] = rt
    pm._state.update(runtime=rt, made=True)
    if page:                                        # the operator's page
        try:
            _state["page"] = make_page(g)
        except Exception:
            log("settings page: FAIL - %s" % traceback.format_exc())
    _hook_game(main, rt)
    main.modes.add(rt)
    log("PadModes joined %s: %d custom mode(s); PadRuntime (dp.mode.Mode, priority %d) beside %d game modes" % (
        type(main).__name__, len(modes), getattr(rt, "priority", PRIORITY), len(main.modes) - 1))
    if port:
        rt.write_port()


def _stock(g, main):
    """The .stock files: the game's modes score through Main.score(ScoringEntry), so that call is the one changed (a
    new entry with the new points: the game's own entries are shared constants), and dp.mode.Mode's handle_event
    keeps a mode's shots_off switches from it."""
    pm = _pm()
    stock = pm.load_stock(pm.MODE_DIR)
    if not stock:
        return
    import dp.mode
    S = sys.modules.get("game.scoring")

    def with_points(e, n):
        if S is None or not isinstance(e, S.ScoringEntry):
            return e
        return S.ScoringEntry(getattr(e, "name", "PAD .stock"), n, getattr(e, "category", None),
                              getattr(e, "type", None))
    pm.install_stock(g, stock, base=dp.mode.Mode, score_on=(type(main), "score"),
                     entry=(lambda e: getattr(e, "score", None), with_points))


def dp_lines(mode, title, value, lines):
    """An opaque layer of the game's own fonts: *title* small, *value* big, then the small *lines*."""
    import dp
    names = _fonts()
    big = _pick_font(TITLE_FONT, names, TITLE_FONT)
    small = _pick_font(TEXT_FONT, names, TEXT_FONT)
    w, h = _display_size(_state["main"])
    rows = [(small, title), (big, value)] + [(small, t) for t in lines]
    layers = []
    for (f, text), y in zip(rows, _line_tops([f for f, _text in rows], h)):
        t = dp.TextLayer(w // 2, y, _font(mode, f), justify="center")
        t.set_text(str(text))
        layers.append(t)
    layer = dp.GroupedLayer(w, h, layers)
    layer.opaque = True                 # the attract screen stays under it, not through it
    return layer


def make_page(g):
    """The settings page's mode over dp's Mode (its rows, the practice menu, co-op's result), drawn as a dp layer of
    the game's own fonts."""
    pm = _pm()

    class DpPage(pm._page_class(_base())):
        # the colour DMD is narrower than a screen: shorter help lines
        PAGE_HELP = ("LEFT: NEXT   RIGHT: CHANGE", "BOTH: SAVE AND CLOSE")
        PR_HELP = ("FLIPPERS: CHOOSE", "START: PLAY")

        def pad_show(self, title, value, lines):
            self.layer = dp_lines(self, title, value, [t for t, _colour in lines])

        def pad_clear(self):
            self.layer = None
    return DpPage(g)


def _hook_game(main, rt):
    """The game's own calls, as procgame's evt_ events."""
    cls = type(main)

    def wrap(name, before=None, after=None):
        orig = getattr(cls, name, None)
        if orig is None:
            log("the game has no %s: that event never reaches the modes" % name)
            return

        def f(self, *a, **k):
            if before is not None and self is main:
                try:
                    before()
                except Exception:
                    log("%s (before): %s" % (name, traceback.format_exc()))
            r = orig(self, *a, **k)
            if after is not None and self is main:
                try:
                    after()
                except Exception:
                    log("%s (after): %s" % (name, traceback.format_exc()))
            return r
        setattr(cls, name, f)

    def back_in():
        if rt not in main.modes:
            main.modes.add(rt)
        page = _state.get("page")
        if page is not None and page not in main.modes:
            main.modes.add(page)

    def ball_over(tilted=False):
        """The ball ended, for the runtime and the page (spoken scores)."""
        page = _state.get("page")
        if tilted:
            rt.evt_tilt()
        else:
            rt.evt_ball_ending()
        if page is not None:
            page.evt_tilt_ball_ending() if tilted else page.evt_ball_ending()

    wrap("reset", after=back_in)                   # boot and every game's end empty the mode queue
    wrap("start_game", before=lambda: (back_in(), rt.evt_game_starting()))
    wrap("ball_starting", after=rt.evt_ball_starting)
    wrap("ball_ended", before=ball_over)
    wrap("game_ended", before=rt.evt_game_ending)
    _practice_balls(cls, main)
    t = sys.modules.get("game.modes.tilt")
    tc = getattr(t, "Tilt", None) if t is not None else None
    if tc is not None and hasattr(tc, "tilt"):
        orig_tilt = tc.tilt

        def tilt(self, *a, **k):
            r = orig_tilt(self, *a, **k)
            try:
                ball_over(True)
            except Exception:
                log("tilt: %s" % traceback.format_exc())
            return r
        tc.tilt = tilt
    else:
        log("the game has no game.modes.tilt.Tilt: a tilt ends the modes at the ball's end only")
    log("the game's start_game, ball_starting, ball_ended, game_ended, reset and tilt are the modes' events")


def _practice_balls(cls, main):
    """A practice game is one ball in every kind of game: the bowling and wizard games answer get_balls_per_game with
    a number of their own, not balls_per_game."""
    orig = getattr(cls, "get_balls_per_game", None)
    if orig is None:
        return

    def get_balls_per_game(self, *a, **k):
        if self is main and _pm().PRACTICE["game"] is not None and getattr(self, "ball", 0):
            return self.balls_per_game
        return orig(self, *a, **k)
    cls.get_balls_per_game = get_balls_per_game


# ================================================================================================ the panel
def _assets():
    """The game's Assets mode (game.modes.assets): every DMD font of the game's, loaded, as font_<name>."""
    mod = sys.modules.get("game.modes.assets")
    for v in (vars(mod).values() if mod is not None else ()):
        inst = getattr(v, "instance", None) if isinstance(v, type) else None
        if inst is not None and hasattr(inst, "font_19px_clarendon_yellow"):
            return inst
    return None


def _fonts():
    """The game's DMD font names (its Assets mode's font_<name>; else assets/fonts/<name>.txt, as dp.font.Font
    loads them)."""
    a = _assets()
    if a is not None:
        return sorted(k[5:] for k in vars(a) if k.startswith("font_"))
    try:
        import dp
        d = dp.Main.asset_file("assets/fonts/")
    except Exception:
        d = "assets/fonts/"
    try:
        return sorted(n[:-4] for n in os.listdir(d) if n.endswith(".txt"))
    except OSError:
        return []


#: the panel's fonts when the mode names none: the game's own message popup's, and its 10 px gold-on-white
TITLE_FONT, TEXT_FONT = "19px_clarendon_yellow", "10px_cambriabold_white"


def _font(rt, name):
    """The game's loaded font of that name, else one loaded for us."""
    a = _assets()
    f = getattr(a, "font_" + name, None) if a is not None else None
    if f is None:
        import dp
        f = dp.Font(rt, name)
        f.load()
    return f


def _font_height(name):
    import re
    nums = [int(x) for x in re.findall(r"\d+", name)]
    return nums[0] if nums else 0


_ink = {}           # font name -> (the first row its capitals, digits and commas use, the row after the last)


def _font_ink(name):
    """The rows of a font's cell its capitals, digits and commas are drawn in. The name's px is the letters' size
    only: 19px_clarendon_yellow draws them in rows 4 to 28 of a 35-row cell. The font is a .cdmd picture, 10 cells
    wide from the space on, 4 bytes a pixel with the opacity first. asset_file's True asks for the path, not the open file."""
    if name not in _ink:
        ink = (0, _font_height(name) or 10)
        try:
            import dp
            import struct
            with open(dp.Main.asset_file("assets/fonts/%s/%s.cdmd" % (name, name), True), "rb") as f:
                head = f.read(16)
                _frames, w, h = struct.unpack("<3I", head[4:16])
                px, cell = bytearray(f.read(w * h * 4)), w // 10
            rows = [y for ch in "N0," for y in range(cell)
                    if max(px[(((ord(ch) - 32) // 10 * cell + y) * w + (ord(ch) - 32) % 10 * cell) * 4:][:cell * 4:4]) > 110]
            if head[:4] == b"dmd\0" and rows:
                ink = (min(rows), max(rows) + 1)
        except Exception as e:
            log("font %s: its letter rows could not be read (%s), its name's size is used" % (name, e))
        _ink[name] = ink
    return _ink[name]


def _line_tops(fonts, h, gap=4):
    """Where to put one line of text per font so the letters stand *gap* rows apart, the block centred in *h*."""
    inks = [_font_ink(f) for f in fonts]
    y = max(0, (h - sum(b - a for a, b in inks) - gap * (len(inks) - 1)) // 2)
    tops = []
    for a, b in inks:
        tops.append(y - a)
        y += b - a + gap
    return tops


def _pick_font(want, names, default):
    for n in (want, default):
        if n and n in names:
            return n
    return names[0] if names else None


def _display_size(main):
    try:    # dp's DisplayController draws on a surface of dp.Display.instance.size
        w, h = sys.modules["dp"].Display.instance.size
        if int(w) > 0 and int(h) > 0:
            return int(w), int(h)
    except Exception:
        pass
    for obj in (main, getattr(sys.modules.get("dp"), "DisplayController", None)):
        inst = getattr(obj, "instance", obj)
        for a, b in (("dmd_width", "dmd_height"), ("width", "height")):
            w, h = getattr(inst, a, 0), getattr(inst, b, 0)
            if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
                return w, h
    return 128, 32


def dp_panel(rt):
    """PadRuntime's layer: the running mode's title, points and seconds left, in the game's own fonts; None when
    no mode of ours shows (or its panel is none)."""
    import dp
    m = rt.shown
    if m is None or not m["running"] or m["cfg"].get("panel", "middle") == "none":
        rt.dp_panel = None
        return None
    secs = int(max(0.0, m["left"]) + 0.999) if m["seconds"] > 0 else -1
    p = rt.dp_panel
    if p is None or p["file"] != m["file"]:
        names = _fonts()
        big = _pick_font(m["cfg"].get("font_title") or m["cfg"].get("font"), names, TITLE_FONT)
        small = _pick_font(m["cfg"].get("font_text"), names, TEXT_FONT)
        if big is None:
            log("%s: the game has no DMD fonts: no panel" % m["name"])
            return None
        w, h = _display_size(_state["main"])
        y, y2 = _line_tops([big, small], h)
        top = dp.TextLayer(w // 2, y, _font(rt, big), justify="center")
        low = dp.TextLayer(w // 2, y2, _font(rt, small), justify="center")
        p = rt.dp_panel = {"file": m["file"], "key": None, "top": top, "low": low,
                           "layer": dp.GroupedLayer(w, h, [top, low])}
        log("%s: panel on the game's display (%dx%d): fonts %s / %s" % (m["name"], w, h, big, small))
    key = (m["title"], m["total"], secs)
    if key != p["key"]:
        p["key"] = key
        p["top"].set_text(str(m["title"]).upper())
        p["low"].set_text(_pm().commas(m["total"]) + (("   %d" % secs) if secs >= 0 else ""))
    return p["layer"]


# ================================================================================================ the port report
def port_report(game):
    main = game.main
    import dp

    def names(coll):
        out = []
        for it in _pm()._items(coll):
            n = getattr(it, "name", None)
            if n and n not in out:
                out.append(n)
        return out

    sws = list(_pm()._items(main.switches))
    sws.sort(key=lambda s: (0, s.number, s.name) if isinstance(getattr(s, "number", None), int) else (1, 0, s.name))
    lamps = names(getattr(main, "leds", None)) + [n for n in names(getattr(main, "lamps", None))]
    sc = getattr(dp, "SoundController", None)
    sounds = sorted((getattr(getattr(sc, "instance", None), "sounds", None) or {}).keys())
    modes, types = [], {}
    for k, mod in sorted(sys.modules.items()):
        if not k.startswith("game.modes") or mod is None:
            continue
        for v in vars(mod).values():
            inst = getattr(v, "instance", None) if isinstance(v, type) else None
            if inst is not None and isinstance(inst, dp.mode.Mode) and type(inst).__name__ not in types:
                modes.append(type(inst).__name__)
                types[type(inst).__name__] = [0, int(getattr(inst, "priority", 0) or 0)]
    modes.sort()
    return {
        "engine": "dp", "runtime": _pm().VERSION, "game_class": type(main).__name__,
        "display": list(_display_size(main)), "screen": "dp_display_controller",
        "switches": [s.name for s in sws], "switch_ids": dict((s.name, getattr(s, "number", "")) for s in sws),
        "switch_labels": dict((s.name, getattr(s, "label", None) or s.name) for s in sws),
        "lamps": lamps, "sounds": sounds, "voice_lines": 0, "sound_paths": {}, "music": [],
        "game_modes": modes, "game_mode_types": types, "fonts": _fonts(), "font_files": {},
        "coils": names(getattr(main, "coils", None)),
        "running_modes": _pm()._running_modes(main, _state.get("rt") or None),
    }
