"""PAD-2495: a mode's own code on a P-ROC game (Spooky's Rick and Morty and Alice Cooper, American Pinball, Dutch Pinball).

``code = <name>`` in a .mode file names ``<name>.py`` beside it (tools/jjp_emu/MODES.md, "A mode's own code on the other
makers").  Nothing is built: padmodes_proc.py reads the file with the mode and calls its functions at the game's moments.
The file leaves out any it does not need::

    def start(m):                       # it has just started
    def shot(m, sw):                    # any switch hit while it runs; return True: the form does not score it
    def scored(m, sw):                  # the form scored one of its shots
    def tick(m):                        # ten times a second while it runs
    def end(m, why):                    # it is over
    def idle(m, sw):                    # any switch hit in a game while it does NOT run: m.start() starts it
    def always(m):                      # ten times a second while a ball is in play, running or not
    def ball(m, what):                  # "game", "start", "drain", "end"
    def game_mode(m, name, started):    # one of the game's own modes started or ended
    place_of = ["name"]; def place(m, name):   # in the place of the game's own mode

A code mode rides on an empty blocks program, so its lamps, words, sounds and flippers are the blocks player's
(padblocks_proc.py) and go back to the game the same way.  Python 2.7 and 3 both play it, and with one meaning: 7 / 2 is
3.5 and print is a function on both.
"""
import os
import re
import sys
import time
import traceback

CALLS = ("start", "shot", "scored", "tick", "end", "idle", "always", "ball", "game_mode", "place")
#: a callback that has not returned after this many seconds is stopped, and the mode's code with it
STALL_S = 2.0
#: this many callbacks that failed, and the mode's code is switched off till the next power-up
MAX_FAULTS = 5
TICK_S = 0.1
#: m.lights' effects, in the order of the blocks' show
EFFECTS = ("dark", "fill", "chase", "wave", "rise", "drain", "breathe")


class Stalled(BaseException):
    """The code went round and round: not an Exception, so its own ``except Exception`` lets it by."""


class Values(object):
    """``m.my``: whatever the code wants to remember."""


def compiled(raw, path):
    """The code object of a mode's Python (bytes), the same language on 2.7 and 3."""
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    lines = text.split("\n")
    for i, ln in enumerate(lines[:2]):            # Python 2 takes no coding line in text that is decoded already
        if re.match(r"[ \t\f]*#.*?coding[:=]", ln):
            lines[i] = "#"
    import __future__
    flags = __future__.division.compiler_flag | __future__.print_function.compiler_flag
    return compile("\n".join(lines), path, "exec", flags, True)


class Code(object):
    """One mode's Python file, called over the blocks player."""

    def __init__(self, path, m, log):
        self.m, self.log = m, log
        self.path = str(path)
        self.file = os.path.basename(self.path)
        self.off = None                 # why it is switched off
        self.faults = 0
        self.until = 0.0
        self.next_tick = self.next_always = 0.0
        self.api = None
        with open(path, "rb") as f:
            raw = f.read()
        self.space = {"__name__": "pad_mode", "__file__": self.path}
        self._guarded(eval, compiled(raw, self.path), self.space)
        self.has = tuple(c for c in CALLS if callable(self.space.get(c)))
        of = self.space.get("place_of") or ()
        self.place_of = [str(x) for x in ([of] if isinstance(of, type("")) else of)] if "place" in self.has else []

    # ------------------------------------------------------------ the guard
    def _line(self, frame, event, arg):
        """Watches the code's own lines, and only those: the game's functions it calls are left alone."""
        if frame.f_code.co_filename != self.path:
            return None
        if time.time() > self.until:
            raise Stalled("line %d" % frame.f_lineno)
        return self._line

    def _guarded(self, fn, *a):
        was, until = sys.gettrace(), self.until
        if not until:
            self.until = time.time() + STALL_S
            sys.settrace(self._line)
        try:
            return fn(*a)
        finally:
            if not until:
                sys.settrace(was)
                self.until = 0.0

    def call(self, what, *a):
        """One of its functions -> what it returned (None: it has none, is switched off or failed)."""
        if self.off or what not in self.has:
            return None
        try:
            return self._guarded(self.space[what], self.api, *a)
        except Stalled as e:
            self.switch_off("%s() did not return after %g s (%s)" % (what, STALL_S, e))
        except Exception:                         # noqa: BLE001 - one bad mode never stops the game
            self.faults += 1
            self.log("%s: %s: %s() failed: %s" % (self.m["name"], self.file, what, traceback.format_exc()))
            if self.faults >= MAX_FAULTS:
                self.switch_off("it failed %d times" % self.faults)
        return None

    def switch_off(self, why):
        self.off = why
        self.log("%s: its code %s is switched off until the next power-up: %s. The mode goes on by its form"
                 % (self.m["name"], self.file, why))


def _num(v):
    return int(v)


def _text(v):
    if isinstance(v, str):
        return v
    try:
        return v.encode("utf-8") if str is bytes else str(v)      # Python 2: a u"" text
    except AttributeError:
        return str(v)


class Api(object):
    """What a mode's code is handed as ``m``.  Every name is the game's own, as in the form."""

    def __init__(self, player, m, code):
        self._p, self._m, self._c = player, m, code
        self._t0 = time.time()
        self.my = Values()

    def _at(self, kind, name):
        """The place of *name* in the empty program's list of its kind."""
        names = self._m["blocks"].names[kind]
        name = _text(name)
        if name not in names:
            names.append(name)
        return names.index(name)

    def _file(self, name):
        files = self._m["blocks"].files
        name = _text(name)
        if not os.path.isfile(os.path.join(self._m["dir"], name)):
            self._p.host.log("%s: %s: no file %s beside the mode" % (self._m["name"], self._c.file, name))
            return None
        if name not in files:
            files.append(name)
        return files.index(name)

    def _do(self, *stmt):
        self._p.stmt(self._m, stmt)

    def _mode(self, name):
        return next((x for x in self._p.every if (x.get("file") or "")[:-5] == _text(name)), None)

    # -- points and time
    def score(self, points):
        """Points through the game's own scoring; they add to the mode's total."""
        self._do("score", ("n", _num(points)))

    def total(self):
        """The mode's total of this run."""
        return self._m.get("total", 0)

    def hits(self, sw=None):
        """The form's scoring shots made this run, or one switch's hits."""
        if sw is None:
            return self._m.get("made", 0)
        return self._m["blocks"].hits.get(self._at("bsw", sw), 0)

    def seconds_left(self):
        return self._p.val(self._m, ("sl",))

    def set_seconds(self, seconds):
        """The clock to this, 1 or more."""
        self._do("sett", ("n", max(1, _num(seconds))))

    def add_seconds(self, seconds):
        """More time (less with a minus, never under 1)."""
        n = _num(seconds)
        if n < 0:
            n = min(0, max(n, 1 - self.seconds_left()))
        self._do("addt", ("n", n))

    def ms(self):
        """Milliseconds since it started."""
        return int((time.time() - self._t0) * 1000)

    def now(self):
        """A clock in milliseconds that runs all the time."""
        return int(time.time() * 1000)

    # -- the mode
    def div(self, a, b):
        """a divided by b, whole; 0 when b is 0."""
        return int(a) // int(b) if int(b) else 0

    def mod(self, a, b):
        """What is left over of a divided by b; 0 when b is 0."""
        return int(a) % int(b) if int(b) else 0

    def start(self):
        """From idle(), always() or place(): start it, if a start rule could."""
        self._do("startm")

    def end(self):
        self._do("endm")

    def running(self):
        return bool(self._m["running"])

    def can_start(self):
        return self._p.cond(self._m, ("can",))

    def start_mode(self, mode):
        """Another of your modes, by its file's name without .mode."""
        self._do("startn", _text(mode))

    def end_mode(self, mode):
        self._do("endn", _text(mode))

    def place_pass(self):
        """From place(): the game's own mode runs after all."""
        self._do("pass")

    def setting(self, key):
        """One of its rows in the operator menu: its number, or the choice's place (0 is the first)."""
        return self._p.host.setting(self._m, _text(key))

    # -- the screen
    def title(self, text):
        self._do("title", _text(text), 0, ("n", 0))

    def words(self, text, rgb=0xffffff):
        """Big words on the mode's screen; "" takes them away."""
        self._do("words", _text(text), 0, ("n", 0), _num(rgb))

    def hud(self, text):
        """The line under the title; "" takes it away."""
        self._do("hud", _text(text), 0, ("n", 0))

    def award(self, text, sub="", ms=2000):
        """An award's words, for ms milliseconds."""
        self._do("award", _text(text), 0, ("n", 0), _text(sub), _num(ms))

    def progress(self, value):
        """This number in place of the mode's total, until it ends."""
        self._do("prog", ("n", _num(value)))

    # -- the game's things
    def sound(self, name):
        """One of the game's sounds."""
        self._do("gsnd", self._at("bsnd", name))

    def file_sound(self, name):
        """A sound file beside the mode."""
        k = self._file(name)
        if k is not None:
            self._do("snd", k)

    def music(self, name=""):
        """A music file beside the mode from now on; "" is the form's music again."""
        k = self._file(name) if name else -1
        if k is not None:
            self._do("music", k)

    def lamp(self, name, rgb, flashes=0):
        """A lamp in a colour (0xRRGGBB), flashing this many times a second (0: steady)."""
        if not self._p.host.has_lamp(_text(name)):
            self._p.host.log("%s: %s: no lamp %s on this game" % (self._m["name"], self._c.file, _text(name)))
            return False
        self._do("lamp", self._at("blamp", name), _num(rgb), _num(flashes))
        return True

    def lamp_fade(self, name, rgb, ms):
        """From the colour it shows now to rgb over ms milliseconds."""
        self._do("fade", self._at("blamp", name), _num(rgb), _num(ms))

    def lamp_off(self, name):
        """The lamp is the game's again."""
        self._do("lampoff", self._at("blamp", name))

    def lights(self, show, names=(), effect="chase", rgb=0xffffff, rgb2=0, ms=1000, size=1):
        """An effect over a list of lamps, first to last: show 0-7, effect one of EFFECTS. No names: that show is off."""
        if not names:
            self._do("showoff", _num(show))
        elif effect not in EFFECTS:
            raise ValueError("m.lights: the effect is one of %s, not %r" % (", ".join(EFFECTS), effect))
        else:
            self._do("show", _num(show), EFFECTS.index(effect), _num(rgb), _num(rgb2), _num(ms), _num(size),
                     [self._at("blamp", n) for n in names])

    def game_show(self, name):
        """One of the game's own light shows, once."""
        self._do("gshow", self._at("bgshow", name))

    def coil(self, name, ms=0):
        """Pulse a coil (0: its own pulse), or hold it for ms."""
        self._do("coil", self._at("bcoil", name), _num(ms))

    def multiball(self, balls, ball_save=0):
        self._do("mb", _num(balls), _num(ball_save))

    def ball_save(self, seconds):
        self._do("save", _num(seconds))

    def hold_ball(self, on):
        """True: no ball moves until you say False or the mode ends."""
        self._do("hold", 1 if on else 0)

    def flippers(self, on):
        """False: the flippers are dead. The mode's end puts them back."""
        self._do("flip", 1 if on else 0)

    def balls(self):
        """The balls in play."""
        return self._p.host.balls()

    def game_sounds(self, on):
        """False: the game's own sounds are silent. The mode's end puts them back."""
        self._do("hear", 1 if on else 0)

    def music_duck(self, keep):
        """How much of the music is left under a callout, 0 to 100."""
        self._do("duck", _num(keep))

    # -- the game
    def player(self):
        """The player up, 1 to 4 (0: no game)."""
        return self._p.host.player_up()

    def played(self, name):
        """Whether the player up has played that mode of the game's, this game."""
        return bool(self._p.played.get((self._p.host.side(), _text(name))))

    def saved_get(self, key, player=0, default=0):
        """A saved number: a player's (1 to 4) or everyone's (0)."""
        st = self._p.store
        return default if st is None else st.get(_text(key), _num(player), default)

    def saved_put(self, key, value, player=0):
        """Save a number over games and power cycles."""
        if self._p.store is not None:
            self._p.store.put(_text(key), _num(player), _num(value))

    def log(self, text):
        """A line in the log, with the mode's name."""
        self._p.host.log("%s says: %s" % (self._m["name"], _text(text)))


def attach(player, m):
    """The Api of a mode that has code, over the player that calls it."""
    c = m.get("code_run")
    if c is not None:
        c.api = Api(player, m, c)
        m["blocks"].names["bgm"] = list(c.place_of)
