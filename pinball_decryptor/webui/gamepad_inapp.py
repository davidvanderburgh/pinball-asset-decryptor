"""A controller's helper for a game this app runs itself (PAD-2528): Stern SAM, Spike 1 and Spooky's pinHeck games.

Every other maker's helper is a process beside the game (tools/ap_emu/padstream.py, tools/spike2_emu/padjoy.py).
These games have no such place, but the app holds their switches already, so the helper is this: the same lines on
the same pipes (``stdin.write``, ``stdout.readline``, ``wait``, ``kill``), read by a thread instead of a process.  What
a press means by the switch names, and what each coil feels like, is padstream.py's own code.

A game is an object with ``table()`` (padstream's switches.json shape), ``send(n, down)``, ``ball(what)``,
``coils()`` (the coils that fired since the last call) and ``alive()``.
"""
import functools
import importlib.util
import json
import os
import queue
import re
import sys
import threading
import time

#: between two looks at the pipe and the coils
LOOK_S = 0.01
#: a switch map can arrive minutes into a first start
TABLES_S = 2.0
#: the SAM coils that are the same in every game: the trough's kicker, the auto launcher and the two flippers
SAM_COILS = {1: "kick", 2: "kick", 15: "flipper", 16: "flipper"}
#: the same four on a Whitestar board
WHITESTAR_COILS = {1: "kick", 2: "kick", 46: "flipper", 48: "flipper"}


@functools.lru_cache(maxsize=1)
def rules():
    """tools/ap_emu/padstream.py: a script beside the rigs, not a package, so it is loaded by its path."""
    from . import emulate_core
    tools = os.path.dirname(os.path.abspath(emulate_core.rig_dir()))
    path = os.path.join(tools, "ap_emu", "padstream.py")
    spec = importlib.util.spec_from_file_location("pad_padstream", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pad_padstream"] = mod
    spec.loader.exec_module(mod)
    return mod


class Feel:
    """What the coils that fired feel like: by the game's own numbers, or by the switch the ball just hit."""

    def __init__(self, known, clock=time.monotonic):
        self.known, self.clock = known, clock
        self.near, self.last = {}, {}

    def closed(self, n, tables):
        """The player closed switch *n*."""
        for kind in ("sling", "pop"):
            if n in tables.hits[kind]:
                self.near[kind] = self.clock()

    def lines(self, coils):
        P, now, out = rules(), self.clock(), []
        for coil in coils:
            kind = self.known.get(coil) if self.known else "kick"
            if kind in (None, "kick"):
                for k in ("sling", "pop"):
                    if now - self.near.get(k, -1e9) <= P.NEAR_S:
                        kind = k
                        del self.near[k]            # one hit, one shake
                        break
            if kind is None:
                continue
            key = kind if kind == "flipper" else coil
            seen, self.last[key] = self.last.get(key), now
            if seen is None or now - seen >= (P.HELD_S if kind == "kick" else P.AGAIN_S):
                out.append("R %s %.2f %.2f %d" % ((kind,) + P.FEEL[kind]))
        return out


class InApp:
    """The helper: what a process and its two pipes are to webui/gamepad_card.py."""

    def __init__(self, game, known=None, clock=time.monotonic):
        self.game, self.clock = game, clock
        self.stdin = self.stdout = self
        self._in, self._out = queue.Queue(), queue.Queue()
        self._buf = b""
        self._end = threading.Event()           # hung up
        P = rules()
        self.tables = P.Tables("cgc")           # only its name matching: no file of a rig is read
        self.feel = Feel(known, clock)
        self.hold = P.Hold(self._ask, clock)
        self.presses = P.Presses(self.hold, self.tables)
        self._table = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="gamepad-inapp")
        self._thread.start()

    # -- a process, to the card ---------------------------------------
    def write(self, data):
        if self._end.is_set() or not self._thread.is_alive():
            raise OSError("the game is gone")
        self._in.put(data)

    def flush(self):
        pass

    def readline(self):
        return self._out.get()

    def close(self):
        self._end.set()

    kill = close

    def poll(self):
        return None if self._thread.is_alive() else 0

    def wait(self, timeout=None):
        self._thread.join(timeout)
        return self.poll()

    # -- the game -------------------------------------------------------
    def _say(self, text):
        self._out.put(text.encode("utf-8") + b"\n")

    def _ask(self, line):
        _sw, n, level = line.split()
        if level == "1":
            self.feel.closed(int(n), self.tables)
        self.game.send(int(n), level == "1")

    def _look_at_tables(self):
        table = self.game.table()
        if table == self._table:
            return
        self._table = table
        self.tables.use(table)
        d = self.tables.describe()
        d["missing"] = [a for a in d["missing"] if a not in ("launch", "drain", "pause")]
        if not hasattr(self.game, "pause"):
            d["missing"].append("pause")
        self._say("ACTIONS " + json.dumps(d))

    def _line(self, line):
        edge = rules().parse(line)
        if edge is None:
            return
        action, level = edge
        if action in ("launch", "drain"):
            if level:
                self.game.ball(action)
        elif action == "coin":
            if level:                           # a coin drops through its switch
                self.presses.do(action, 1)
                self.presses.do(action, 0)
        elif action == "pause":
            if level and hasattr(self.game, "pause"):
                self.game.pause()
        else:
            self.presses.do(action, level)

    def _run(self):
        try:
            self._say("HELLO inapp")
            due = 0.0
            while not self._end.is_set() and self.game.alive():
                try:
                    self._buf += self._in.get(timeout=LOOK_S)
                    while True:
                        self._buf += self._in.get_nowait()
                except queue.Empty:
                    pass
                *whole, self._buf = self._buf.split(b"\n")
                for ln in whole:
                    self._line(ln.decode("utf-8", "replace"))
                self.hold.tick()
                for ln in self.feel.lines(self.game.coils()):
                    self._say(ln)
                if self.clock() >= due:
                    due = self.clock() + TABLES_S
                    self._look_at_tables()
        finally:
            self.hold.release()
            self._out.put(b"")


# ------------------------------------------------------------------ SAM
#: the buttons PinMAME reads itself, as switch numbers no SAM game has
SAM_KEYS = {-1: "start", -2: "coin", -3: "tilt", -4: "select", -5: "plus", -6: "minus", -7: "back"}
SAM_FLIPPERS = {"left": [84], "right": [82]}
#: the numbers above these are the cabinet's own buttons
SAM_PLAYFIELD = 64


class SamGame:
    """A SAM, Whitestar, Sega or Data East game in its player (webui/emulate_sam_core.py)."""

    def __init__(self, player, table):
        self.player, self._table = player, table
        self.player.fired.clear()

    @staticmethod
    def of(info):
        """The game's own names, from its ``ready``."""
        fixed = set(info["trough"]) | {info["lane"]}
        rows, action = [], None
        for n, name in sorted((int(n), name) for n, name in info["names"].items()):
            up = name.strip().upper()
            if up in ("", "NOT USED") or n in SAM_FLIPPERS["left"] + SAM_FLIPPERS["right"]:
                continue
            if action is None and re.search(r"\b(FIRE|LAUNCH|ACTION)\b.*\bBUTTON\b|\bGUN TRIGGER\b", up):
                action = n
            rows.append({"n": n, "name": name,
                         "group": "Cabinet" if n > SAM_PLAYFIELD or n in fixed else "Playfield"})
        # parity: a Whitestar board has no Back button, a Data East one no Minus either
        gone = {"whitestar": ("back",), "de": ("back", "minus")}.get(info.get("board"), ())
        keys = {n: what for n, what in SAM_KEYS.items() if what not in gone}
        rows += [{"n": n, "name": what, "group": "Cabinet"} for n, what in keys.items()]
        rows += [{"n": ns[0], "name": what + " flipper", "group": "Cabinet"} for what, ns in SAM_FLIPPERS.items()]
        roles = dict({what: [n] for n, what in keys.items()}, **SAM_FLIPPERS)
        if action is not None:
            roles["action"] = [action]
        return {"switches": rows, "roles": roles}

    def table(self):
        return self._table

    def alive(self):
        return self.player.proc.poll() is None

    def send(self, n, down):
        if n in SAM_KEYS:
            return self.player.send(do="key", key=SAM_KEYS[n], down=down)
        button = self.player.info.get("buttons", {}).get(str(n))
        if button:
            return self.player.send(do="key", key=button, down=down)
        return self.player.send(do="switch", n=n, down=down)

    def ball(self, what):
        return self.player.send(do=what)

    def coils(self):
        out = []
        while self.player.fired:
            out.append(self.player.fired.popleft())
        return out


# --------------------------------------------------------------- Spike 1
#: the service buttons are the ball keeper's to press
S1_KEYS = {-4: "select", -5: "plus", -6: "minus", -7: "back"}
#: webui/emulate_jjp_spike1view.py's KEY_TABLE -> the action
S1_ACTIONS = {"Left": "left", "Right": "right", "Up": "upleft", "1": "start", "5": "coin", "t": "tilt"}


class Spike1Game:
    """A Spike 1 game through the switch panel's model."""

    #: the state is a file of the rig: no need to read it at the loop's own rate
    STATE_S = 0.03

    def __init__(self, model, io, live):
        self.model, self.io, self.live = model, io, live
        self.on, self.due = None, 0.0
        self.rules, self.flips = {}, set()      # armed coil -> its switch; the switches of the flipper buttons
        self.seen, self.fired = None, []

    def get(self, coil):
        """The kind of a coil, for Feel: a flipper is the coil a flipper button's switch fires."""
        return "flipper" if self.rules.get(coil) in self.flips else "kick"

    def table(self):
        names, rows = self.model.pad_names()
        early = self.model.early()
        roles = {S1_ACTIONS[k]: [slot] for k, slot in rows.items() if k in S1_ACTIONS}
        if "upleft" in roles:
            roles["left"] = roles.get("left", []) + roles["upleft"]
        action = [n for n, name in names if "ACTION BUTTON" in str(name).upper()]
        if action:
            roles["action"] = action[:1]
        self.flips = {n for what in ("left", "right") for n in roles.get(what, ())}
        sws = [{"n": n, "name": name, "group": "Playfield"} for n, name in names]
        if not early:                           # the home models have no service buttons
            roles.update({what: [n] for n, what in S1_KEYS.items()})
            sws += [{"n": n, "name": what, "group": "Cabinet"} for n, what in S1_KEYS.items()]
        return {"switches": sws, "roles": roles} if names else {"switches": []}

    def alive(self):
        return self.live()

    def send(self, n, down):
        if n in S1_KEYS:
            if down:
                self.io.append_ball_cmd("svc " + S1_KEYS[n])
        else:
            self.model.pad_hold(n, down)
            if down:                            # the board fires these itself and tells nobody
                self.fired += [coil for coil, sw in self.rules.items() if sw == n]

    def ball(self, what):
        self.io.append_ball_cmd({"launch": "plunge"}.get(what, what))

    def coils(self):
        out, self.fired = self.fired, []
        now = time.monotonic()
        if now < self.due:
            return out
        self.due = now + self.STATE_S
        pad = self.io.read_pad()
        if pad is None:                         # a home model: its coils as the panel shows them
            on = {i for i, v in enumerate(self.io.read_state().coils) if v}
            out += [] if self.on is None else sorted(on - self.on)
            self.on = on
            return out
        self.rules = {int(coil): sw for coil, sw in pad["rules"].items()}
        last = max((n for n, _coil in pad["kicks"]), default=0)
        if self.seen is not None and last >= self.seen:     # less: the game was started again
            out += [coil for n, coil in pad["kicks"] if n > self.seen]
        self.seen = last
        return out


# ---------------------------------------------------------------- pinHeck
#: Spooky's pinHeck board has its buttons on fixed inputs, by tools/pinheck_emu/board.py's names; the games' own
#: switch test numbers the playfield but does not name it, so there are no slingshots or pops to press
PH_KEYS = {-1: ("start", "start"), -2: ("coin", "coin"), -3: ("tilt", "tilt"), -4: ("lflip", "left"),
           -5: ("rflip", "right"), -6: ("enter", "select"), -7: ("menu", "back")}


class PinheckFeel:
    """The coils' names (tools/pinheck_emu/games.py) as ``Feel``'s table."""

    @staticmethod
    def get(coil):
        if "SHAKER" in coil:
            return "sling"
        if re.search(r"\bPOP\b", coil):
            return "pop"
        return None if coil == "BALL STOP" else rules().kind_of(coil)


class PinheckGame:
    """A Jetsons, Domino's or Rob Zombie in its window (tools/pinheck_emu/window.py), down the window's own pipe."""

    def __init__(self, proc, fired):
        self.proc, self.fired = proc, fired
        self.fired.clear()
        self._tell("watch")

    def _tell(self, text):
        try:
            self.proc.stdin.write(("pad %s\n" % text).encode("ascii"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass                                # the window closed: alive() says so

    def table(self):
        return {"switches": [{"n": n, "name": name, "group": "Cabinet"} for n, (name, _a) in PH_KEYS.items()],
                "roles": {action: [n] for n, (_name, action) in PH_KEYS.items()}}

    def alive(self):
        return self.proc.poll() is None

    def send(self, n, down):
        self._tell("sw %s %d" % (PH_KEYS[n][0], down))

    def ball(self, what):
        self._tell(what)

    def pause(self):
        self._tell("pause")

    def coils(self):
        out = []
        while self.fired:
            out.append(self.fired.popleft())
        return out
