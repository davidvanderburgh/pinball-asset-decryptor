#!/usr/bin/env python3
"""Play a game with a controller, on every rig that answers a ctl.sh (PAD-2528).

    padstream.py <ap|bof|cgc|cgcpf|dp|p2k|pb|pbio|pedretti|spooky>

tools/spike2_emu/padjoy.py's twin: the same lines in and out, so the app's Game controller card talks to both.

    in   do <action> <0|1>
    out  HELLO <what>          the game's switches are ours
         ACTIONS {"extra": [[action, label]], "missing": [action]}
         R <kind> <low> <high> <ms>    S <level>    SAY <words>    ERR <words>, and exit

End of input lets go of everything held.

TWO STREAMS of the rig's ctl.sh: one takes the presses, the other is asked for `state` and nothing else, so that a
press never waits for an answer it does not need.

WHICH SWITCH IS WHAT comes from the rig's own switches.json, the switch window's table: its keys say which switch the
Start, coin, flipper and service buttons are on this title. Slingshots and pop bumpers have no fixed key, so they go
by name. Barrels of Fun's table is its profile.

WHAT SHAKES is what the board reports its coils did. A board that fires a flipper or a slingshot by its own rule
reports it too, or (FAST: Barrels of Fun and Predator) hands over the rules, and those are read as the board decides
them. Dutch Pinball's games report nothing, so nothing shakes there.
"""
import collections
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if os.path.join(TOOLS, "spike2_emu") not in sys.path:
    sys.path.insert(0, os.path.join(TOOLS, "spike2_emu"))

from joyfeel import AGAIN_S, FEEL, HELD_S, Lines, Presses, kind_of, parse   # noqa: E402

LOOK_S = 0.03           # how often the board is asked what its coils did
TABLES_S = 1.0          # how often the switch table is looked at for a change
MIN_HOLD_S = 0.1        # the games miss a shorter press: a release waits for it, and nothing else does
GONE_S = 2.0            # told this long that there is no game: its run is over
SILENT_S = 10.0         # and this long told nothing: a busy PC answers late
NEAR_S = 0.12           # a nameless coil this soon after a flipper button, or a hit slingshot, is that one's
SHAKE = 0.7

#: rig -> (its folders under /var/tmp, the variable that moves them)
ROOTS = {
    "ap": [("pad_ap", "AP_ROOT")], "bof": [("pad_bof", "BOF_ROOT")], "cgc": [("pad_cgc", "CGC_ROOT")],
    "cgcpf": [("pad_cgcpf", "CGCPF_ROOT")], "dp": [("pad_dp", "DP_ROOT")], "pb": [("pad_pb", "PB_ROOT")],
    "pbio": [("pad_pbio", "PBIO_ROOT")], "pedretti": [("pad_pedretti", "PED_ROOT")],
    "p2k": [("pad_p2k", "P2K_ROOT")],
    "spooky": [("pad_spooky", "SPK_ROOT"), ("pad_spkproc", "SPP_ROOT")],
}
NO_BALLS = ("dp",)              # the game itself feeds the lane, no ball to plunge or drain
NO_PAUSE = ("dp", "bof")
NO_COILS = ("dp",)              # its games report no coil, so nothing shakes

FLIP = "*flip*"
#: outputs with a name that is no hit: lamps, a flip's second winding, a diverter
NOT_HITS = re.compile(r"\b(HOLD|DIV|DIVERT|GI|AUX|BACK ?PANEL|SPOT|BUTTON)\b")
WPC = ("cgc", "pedretti")
#: Pulp Fiction's board numbers its coils and names none: the ones each press fired on the running game
PF_COILS = {"coil 0": "sling", "coil 9": "sling", "coil 16": "flipper", "coil 17": "flipper", "coil 19": "pop"}
FLIPTRONIC = {"coil %d" % n for n in range(29, 37)}     # a WPC game's flipper windings, never named

#: action -> a key of the switch window's map (its first code)
CODES = {"start": "Digit1", "coin": "Digit5", "tilt": "KeyT", "left": "ArrowLeft", "right": "ArrowRight",
         "select": "Enter", "plus": "Equal", "minus": "Minus", "back": "Backspace"}
#: action -> the names it goes by in a table without keys (Dutch Pinball)
NAMES = {
    "start": r"start ?button", "coin": r"coin ?slot ?1|coin ?1|credit ?1?|left ?coin.*|coin", "tilt": r"tilt|plumb.*",
    "left": r"left flipper|flipper lw l|flipper lower left", "right": r"right flipper|flipper lw r|flipper lower right",
    "upleft": r"upper left flipper|flipper up l", "upright": r"upper right flipper|flipper up r",
    "select": r"enter", "plus": r"up", "minus": r"down", "back": r"exit|escape|menu",
    "action": r"action ?button", "button": r"launch ?button|launch ?ball",
}
#: a Barrels of Fun profile's "keys" -> action
PROFILE = {"start": "start", "coin": "coin", "tilt": "tilt", "flipper_left": "left", "flipper_right": "right",
           "flipper_upper_left": "upleft", "flipper_upper_right": "upright", "action": "action", "launch": "button",
           "enter": "select", "exit": "back", "up": "plus", "down": "minus"}
HOLDS = ("left", "right", "upleft", "upright", "start", "action", "coin", "tilt", "lsling", "rsling", "pop",
         "select", "plus", "minus", "back")


def words(text):
    """"leftSlingshotLeaf" -> "left slingshot leaf", "SLING_LEFT" -> "sling left"."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", str(text or ""))
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def is_pop(text):
    return bool(re.search(r"\b(jets?|pops?|pop ?bumpers?\d*|bumpers?)\b", text)) and not re.search(r"popper|target|rubber|skill", text)


def is_sling(text):
    return bool(re.search(r"\bsling(shot)?s?[lr]?\b", text)) and not re.search(r"passive|flipper|rebound", text)


def side(text):
    """"l", "r" or "" (neither, or a third one higher up)."""
    if re.search(r"\bupper\b", text):
        return ""
    for s, pat in (("l", r"\bleft\b|\bl\b|slingl\b"), ("r", r"\bright\b|\br\b|slingr\b")):
        if re.search(pat, text):
            return s
    return ""


def roles(table):
    """{action: [switch numbers]} of a switches.json, and [(action, label, numbers)] for the title's other shots."""
    sws = [s for s in table.get("switches") or [] if isinstance(s, dict) and "n" in s]
    by = {s["n"]: s for s in sws}
    out = {}
    keys = {}
    for k in table.get("keymap") or []:
        for c in k.get("codes") or []:
            if k.get("ns"):
                keys.setdefault(c, [n for n in k["ns"]])
    if keys:
        for action, code in CODES.items():
            if code in keys:
                out[action] = keys[code]
        for action in ("left", "right"):                # the lower one, then the upper
            if len(out.get(action, ())) > 1:
                out["up" + action] = out[action][1:]
        space = keys.get("Space")
        if "ArrowDown" in keys:
            out["action"] = keys["ArrowDown"]
        elif space:
            out["action"] = space                       # a launch button plays the game's shots too
    elif table.get("roles"):
        out.update(table["roles"])
    else:
        named = [(s["n"], words(s.get("name"))) for s in sws]
        for action, pat in NAMES.items():
            for alt in pat.split("|"):                  # the best name first
                hit = [n for n, w in named if re.fullmatch(alt, w)]
                if hit:
                    out[action] = hit[:1]
                    break
    if not keys:
        for action in ("left", "right"):                # the button's second stage, as on the other tables
            if out.get("up" + action):
                out[action] = out.get(action, []) + out["up" + action]
        if "button" in out:
            out.setdefault("action", out["button"])
    slings, pops, kickers = [], [], []
    for s in sws:
        name, label = words(s.get("name")), words(s.get("title") or s.get("label"))
        both = name + " " + label
        if s.get("group") in ("Cabinet", "Trough"):
            continue
        if is_pop(label) or is_pop(name):
            pops.append(s["n"])
        elif is_sling(both):
            slings.append((side(both), s["n"]))
        elif re.search(r"\bkicker\b", both) and side(both):
            kickers.append((side(both), s["n"]))
    if not slings and len(kickers) == 2 and {k[0] for k in kickers} == {"l", "r"}:
        slings = kickers                                # Pulp Fiction's name for them
    for action, s in (("lsling", "l"), ("rsling", "r")):
        got = [n for at, n in slings if at == s]
        if got:
            out[action] = got[:1]
    if pops:
        out["pop"] = pops[:1]
    out = {a: [n for n in ns if n in by] for a, ns in out.items()}
    out = {a: ns for a, ns in out.items() if ns}
    used = {n for a, ns in out.items() for n in ns}
    extra, seen = [], set()
    rows = table.get("rows")
    if rows is None:
        inside = re.compile(r"trough|\beos|mod input|coin|slam|credit")
        rows = [{"ns": [s["n"]], "label": s.get("title") or s.get("label") or s.get("name"),
                 "cabinet": s.get("group", "Playfield") != "Playfield" or inside.search(words(s.get("name")))}
                for s in sws]
    for r in rows:
        ns, label = list(r.get("ns") or []), " ".join(str(r.get("label") or r.get("text") or "").split())
        if not label and len(ns) == 1 and ns[0] in by:
            label = by[ns[0]].get("label") or by[ns[0]].get("name") or ""
        if not ns or not label or r.get("cabinet") or label in seen or set(ns) <= used:
            continue
        seen.add(label)
        extra.append(("key:" + label, label, ns))
    return out, extra, {"sling": {n for _s, n in slings}, "pop": set(pops)}


def profile_table(prof):
    """A Barrels of Fun profile as a switches.json."""
    keys = prof.get("keys") or {}
    trough = set(prof.get("trough_switches") or [])
    out = []
    for s in prof.get("switches") or []:
        cab = "cabinet" in (s.get("tags") or []) or s["n"] < 24
        out.append({"n": s["n"], "name": s.get("const") or "", "label": s.get("label") or s.get("const") or "",
                    "group": "Trough" if s["n"] in trough else "Cabinet" if cab else "Playfield"})
    return {"title": prof.get("title", ""), "switches": out,
            "roles": {PROFILE[k]: [n] for k, n in keys.items() if k in PROFILE},
            "coils": {str(c["n"]): c.get("label") or c.get("const") for c in prof.get("coils") or []}}


class Tables:
    """This title's switches and coils, read again when the file changes."""

    def __init__(self, rig, slot="0", env=os.environ):
        self.rig, self.slot, self.env = rig, slot, env
        self.stamp = None
        self.map, self.extra, self.hits, self.coils = {}, [], {"sling": set(), "pop": set()}, {}

    def rigs(self):
        return [os.path.join(self.env.get(var) or "/var/tmp/" + d, "rig" + self.slot) for d, var in ROOTS[self.rig]]

    def path(self):
        """The running title's table: with two sorts of rig, the one written last."""
        if self.rig == "bof":
            try:
                with open(os.path.join(self.rigs()[0], "title")) as f:
                    title = os.path.basename(f.read().strip())
            except OSError:
                return None
            return os.path.join(TOOLS, "bof_emu", "profiles", title + ".json")
        got = [p for r in self.rigs() for p in glob.glob(os.path.join(r, "switches.json"))]
        return max(got, key=os.path.getmtime) if got else None

    def refresh(self):
        """True when anything changed."""
        path = self.path()
        try:
            st = os.stat(path) if path else None
            stamp = (path, st.st_mtime_ns, st.st_size) if st else None
            if stamp is None or stamp == self.stamp:
                return False
            with open(path, encoding="utf-8") as f:
                table = json.load(f)
        except (OSError, ValueError):
            return False                                # being written: the next look has it
        self.stamp = stamp
        self.use(profile_table(table) if self.rig == "bof" else table)
        return True

    def use(self, table):
        self.map, self.extra, self.hits = roles(table)
        coils = table.get("coils")              # names here; places on the playfield in American Pinball's
        self.coils = {str(k): v for k, v in coils.items()} if isinstance(coils, dict) else {}
        if self.rig == "spooky" and not self.coils:
            self.coils = self._pinotaur(table)

    @staticmethod
    def _pinotaur(table):
        """The two Spooky titles whose coils have names (spktitles.py)."""
        try:
            sys.path.insert(0, os.path.join(TOOLS, "spooky_emu"))
            import spktitles
            for t in spktitles.TITLES.values():
                if table.get("title") in (t.get("title"), t.get("name")) and t.get("coils"):
                    return {str(k): v for k, v in t["coils"].items()}
        except (ImportError, AttributeError):
            pass
        return {}

    def holds(self, action):
        for a, _label, ns in self.extra:
            if a == action:
                return list(ns), None
        return list(self.map.get(action, ())), None

    def watched(self):
        """The switches whose closing says what a nameless coil was."""
        return self.hits["sling"] | self.hits["pop"] | set(self.map.get("left", ())) | set(self.map.get("right", ()))

    def describe(self):
        missing = [a for a in HOLDS if a not in self.map] if self.map else []
        if self.rig in NO_BALLS:
            missing += ["drain"] + ([] if "button" in self.map else ["launch"])
        if self.rig in NO_PAUSE:
            missing.append("pause")
        return {"extra": [[a, label] for a, label, _ns in self.extra], "missing": missing,
                "still": self.rig in NO_COILS}


class Hold:
    """Switches down the rig's pipe. A release waits until its press is MIN_HOLD_S old, on the loop's clock."""

    def __init__(self, ask, clock=time.monotonic):
        self.ask, self.clock = ask, clock
        self.down, self.due = {}, {}

    def handle(self, what):
        _kind, n, level = what
        if level:
            if self.due.pop(n, None) is not None:       # pressed again before it was let go
                self.ask("sw %d 0" % n)
            self.down[n] = self.clock()
            self.ask("sw %d 1" % n)
        elif n in self.down:
            self.due[n] = self.down[n] + MIN_HOLD_S
            self.tick()

    def tick(self):
        now = self.clock()
        for n in [n for n, t in self.due.items() if t <= now]:
            del self.due[n]
            self.down.pop(n, None)
            self.ask("sw %d 0" % n)

    def release(self):
        for n in list(self.down):
            self.ask("sw %d 0" % n)
        self.down.clear()
        self.due.clear()


class Feel:
    """What the board's coils did since the last look, as the lines to send."""

    def __init__(self, rig, tables, clock=time.monotonic):
        self.rig, self.tables, self.clock = rig, tables, clock
        self.seen = None                # coil -> its count or stamp
        self.sw = None
        self.on = set()                        # FAST drivers told to stay on
        self.log_at = None
        self.near = {}                  # kind -> when its switch last closed
        self.last = {}
        self.shaking = set()
        self.level, self.level_till = 0.0, 0.0

    def name(self, coil):
        if self.rig == "cgcpf":
            return coil if coil in PF_COILS else ""
        if self.rig == "pb":
            return ""                   # numbers, and no names for them
        if self.rig in ("ap", "cgc", "pedretti") or not self.tables.coils and not coil.isdigit():
            return coil
        if coil == FLIP:
            return coil
        try:                            # FAST's drivers are hex, the profile's coils are not
            key = str(int(coil, 16)) if self.rig == "bof" else str(coil)
        except ValueError:
            key = coil
        return self.tables.coils.get(key, "")

    def fired(self, state):
        """The coils that fired since the last look (None: the first look is old news)."""
        c = state.get("coils") or {}
        if self.rig == "bof":
            log = [e for e in state.get("driver_log") or [] if len(e) == 2]
            new = [e for e in log if self.log_at is not None and e[0] > self.log_at]
            first, self.log_at = self.log_at is None, max([e[0] for e in log] + [self.log_at or 0.0])
            out = []
            for _t, arg in new:
                p = str(arg).split(",")
                if self._told(p):
                    out.append(p[0])
            return None if first else out
        now = c.get("fires") or c.get("fired") or state.get("fired") or {}
        now = {k: json.dumps(v) for k, v in now.items()}
        old, self.seen = self.seen, now
        if old is None:
            return None
        out = [k for k, v in now.items() if old.get(k) != v]
        if self.rig == "pb":
            hot = []
            for k in out:
                try:
                    p = str(json.loads(now[k])[1]).split(",")
                except (ValueError, IndexError, TypeError):
                    continue
                if self._told(p):
                    hot.append(k)
            return hot
        return out

    def _told(self, p):
        """TL:<driver>,<what>, True for a pulse: 01 is one, 03 is on until told otherwise (a motor, or a button's lamp
        flashing: no hit)."""
        d, what = p[0].upper(), p[1].lstrip("0") if len(p) > 1 else ""
        (self.on.add if what == "3" else self.on.discard)(d)
        return what == "1"

    def look(self, state):
        now = self.clock()
        sw = {int(n) for n, v in (state.get("switches") or {}).items() if v}
        closed = sw - self.sw if self.sw is not None else set()
        self.sw = sw
        m, hits = self.tables.map, self.tables.hits
        for kind, ns in (("sling", hits["sling"]), ("pop", hits["pop"]),
                         ("flipper", set(m.get("left", [])) | set(m.get("right", [])))):
            if closed & ns:
                self.near[kind] = now
        coils = self.fired(state)
        if coils is None:
            return []
        coils += [d for d, n in (state.get("armed") or {}).items() if n in closed]      # FAST fires these by itself
        c = state.get("coils") or {}
        on = c.get("on") or []
        balls = state.get("balls") if isinstance(state.get("balls"), dict) else {}
        if closed & (set(m.get("left", [])) | set(m.get("right", []))) and (
                self.rig == "pedretti" and FLIPTRONIC & set(on)
                or self.rig == "pbio" and c.get("enabled") and (balls.get("in_play") or balls.get("shooter"))):
            coils.append(FLIP)                          # these machines flip by themselves while the game lets them
        out = []
        if not state.get("paused"):
            for coil in coils:
                name = self.name(coil)
                if "SHAKER" in name.upper():
                    self.level_till = now + 0.3
                    continue
                kind = self.kind(name, now)
                if kind is None:
                    continue
                key = kind if kind == "flipper" else coil       # its power and its hold winding are one flip
                seen = self.last.get(key)
                self.last[key] = now
                if seen is None or now - seen >= (HELD_S if kind == "kick" else AGAIN_S):
                    out.append("R %s %.2f %.2f %d" % ((kind,) + FEEL[kind]))
        level = SHAKE if self._shaker_on(state) or now < self.level_till else 0.0
        level = 0.0 if state.get("paused") else level
        if level != self.level:
            self.level = level
            out.append("S %.2f" % level)
        return out

    def kind(self, name, now):
        if name == FLIP or self.rig in WPC and name in FLIPTRONIC:
            return "flipper"
        if self.rig == "cgcpf" and name in PF_COILS:
            return PF_COILS[name]
        if self.rig in WPC and name.startswith("coil "):
            return None                                 # a flasher: the real coils have names
        if name:
            up = words(name).upper()
            if NOT_HITS.search(up):
                return None
            return "pop" if is_pop(up.lower()) else kind_of(up)
        for kind in ("sling", "pop", "flipper"):
            if now - self.near.get(kind, -1e9) <= NEAR_S:
                return kind
        return "kick"

    def _shaker_on(self, state):
        c = state.get("coils") or {}
        held = list(c.get("on") or c.get("held") or self.on)
        return any("SHAKER" in self.name(str(x)).upper() for x in held)


class Stream:
    """One ``ctl.sh --stream``: a line out, a JSON line back, answered in order."""

    def __init__(self, rig, on_reply):
        self.on_reply = on_reply
        self.asked = collections.deque()
        self.gone = False
        self.p = subprocess.Popen(["bash", os.path.join(TOOLS, rig + "_emu", "ctl.sh"), "--stream"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        threading.Thread(target=self._read, daemon=True).start()

    def ask(self, line):
        self.asked.append(line)
        try:
            self.p.stdin.write((line + "\n").encode())
        except (OSError, ValueError):
            self.gone = True

    def _read(self):
        for raw in iter(self.p.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            asked = self.asked.popleft() if self.asked else ""
            try:
                got = json.loads(line)
            except ValueError:
                got = {"ok": True} if line.startswith("ok") else {"err": re.sub(r"^err\s*", "", line)}
            self.on_reply(asked, got if isinstance(got, dict) else {})
        self.gone = True

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(2)
        except subprocess.TimeoutExpired:
            self.p.kill()


class Watch:
    """The latest ``state``, asked for again LOOK_S after the last answer."""

    def __init__(self, rig, stream=Stream):
        self.stream = stream(rig, self._got)
        self.state, self.fresh, self.waiting = None, False, False
        self.asked_at = 0.0

    def _got(self, _asked, reply):
        self.state = reply
        self.fresh, self.waiting = True, False

    def poll(self, now):
        """A state not seen before, or None."""
        got = self.state if self.fresh else None
        self.fresh = False
        if not self.waiting and now - self.asked_at >= LOOK_S and not self.stream.gone:
            self.waiting, self.asked_at = True, now
            self.stream.ask("state")
        return got


def is_up(state):
    return bool(state) and state.get("up", True) is not False and "switches" in state and not state.get("err")


def wait_for_game(rig, tables, lines, stream=Stream):
    """A Watch on a game that answers, or None when the app went away. However long that takes: the app hangs up
    when the run is over."""
    while not lines.eof:
        w = Watch(rig, stream)
        end = time.monotonic() + 5
        while not lines.eof and time.monotonic() < end and not w.stream.gone:
            lines.get(0.05)                 # presses before the game is there are not kept
            tables.refresh()
            if is_up(w.poll(time.monotonic())) and tables.map:
                return w
        w.stream.close()
        lines.get(0.5)
    return None


def main(argv, stdin=None, out=None, stream=Stream, tables=None):
    rig = argv[0] if argv else ""
    if tables is None and rig not in ROOTS:
        sys.exit(__doc__)
    out = out or sys.stdout
    lock = threading.Lock()

    def send(text):
        with lock:
            out.write(text + "\n")
            out.flush()

    def answered(asked, got):
        why = got.get("err") or got.get("error")
        if why and asked in ("plunge", "drain"):
            try:
                send("SAY " + str(why))
            except (OSError, ValueError):
                pass

    lines = Lines((stdin or sys.stdin).fileno())
    tables = tables or Tables(rig, os.environ.get("PAD_SLOT") or "0")
    watch = wait_for_game(rig, tables, lines, stream)
    if watch is None:
        return 0
    ctl = stream(rig, answered)
    hold = Hold(ctl.ask)
    presses, feel = Presses(hold, tables), Feel(rig, tables)
    paused = False
    try:
        send("HELLO padstream " + rig)
        send("ACTIONS " + json.dumps(tables.describe()))
        now = time.monotonic()
        due, seen_up, heard = now + TABLES_S, now, now
        while not lines.eof:
            for ln in lines.get(0.005):
                edge = parse(ln)
                if edge is None:
                    continue
                action, level = edge
                if action == "pause":
                    if level and rig not in NO_PAUSE:
                        paused = not paused
                        ctl.ask("pause %d" % paused)
                elif action in ("launch", "drain") and rig not in NO_BALLS:
                    if level:
                        ctl.ask("plunge" if action == "launch" else "drain")
                elif action == "launch":
                    presses.do("button", level)
                elif action == "coin":
                    if level:                   # a coin drops through its switch, however long the button is down
                        presses.do(action, 1)
                        presses.do(action, 0)
                else:
                    presses.do(action, level)
            hold.tick()
            now = time.monotonic()
            state = watch.poll(now)
            if state is not None:
                heard = now
            if state is not None and is_up(state):
                seen_up = now
                paused = bool(state.get("paused"))
                for ln in feel.look(state):
                    send(ln)
            if heard - seen_up > GONE_S or now - heard > SILENT_S or ctl.gone or watch.stream.gone:
                send("ERR the game is gone")        # the app starts us again while its run is up
                break
            if now >= due:
                due = now + TABLES_S
                if tables.refresh():
                    send("ACTIONS " + json.dumps(tables.describe()))
    except (BrokenPipeError, OSError):
        pass                                        # the app went away: release below
    finally:
        hold.release()
        ctl.close()
        watch.stream.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
