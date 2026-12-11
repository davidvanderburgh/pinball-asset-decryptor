"""Blocks modes on a Pinball Brothers game (PAD-2035): the Jersey Jack blocks program, played by PAD's PB runtime.

A PB mode made of blocks is a ``.mode`` file (its settings: start, scoring shots, seconds, sounds, lamps, screen) and
beside it ``<the same name>.blocks.json``: the program the Modes tab's Blocks editor makes, in the format of
``pinball_decryptor/plugins/jjp/block_modes.py`` (the same editor, the same checks). Nothing is compiled on the user's
PC: mkpbmodes writes the program into ``padmodes.cfg`` as compact lines under its mode, and the runtime's interpreter
(``tools/padvm/pbblocks.h``) plays them inside the game:

    bvars <reset> ...            one per variable: 0 starts at 0 each time the mode starts, 1 kept between runs
    btimers <n>                  the program's timers
    bfile <file>                 one per file of its own it plays (sounds, music, clips), in order: their numbers
    bstock <g> ...               the game's own modes "a game mode of its own runs" watches
    bs <hat> <body>              one per script

A body is ``<count> <statement> ...``; a statement, a value and a condition are a word and its arguments (WORDS, in
pbblocks.h's order). Numbers are whole; switches, lamps, coils and sounds the game's own numbers; a game mode ``t:<hex>``
(a timed mode) or ``m:<hex>`` (a multiball); a text ``'`` and the text, percent-encoded. Colours of the game's lamps
are its own 0x00RRGGBB (0-15 a channel), a colour on the screen 0xRRGGBB.

What a PB game cannot do is left out of the palette (``catalogue``): menus and video modes (none on PB), the flippers,
holding the ball, the weapon multiplier, the game's sounds on and off and the music's dip (no call in the game for
them), the mode's settings rows, all its start_all modes played and a lamp being fitted (every PB lamp is).
"""
import importlib.util
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SUFFIX = ".blocks.json"

_JB = []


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
    J.HATS = tuple(J.HATS) + ("game_mode",)
    J.OPS = tuple(J.OPS) + ("place_pass",)
    J.IDLE_HATS = tuple(J.IDLE_HATS) + ("game_mode",)
    words, stmts = J.hat_words, J.stmt_words
    J.hat_words = lambda h: ("when the game starts its %s (in its place)" % (place_name(h) or "(no mode)")
                             if h.get("kind") == "game_mode" else words(h))
    J.stmt_words = lambda b: "Let the game's mode run" if b.get("op") == "place_pass" else stmts(b)


def place_name(h):
    """A game-mode hat's mode: its name, as the editor saved it."""
    return str((h or {}).get("name") or "").strip()


#: what PB plays (pbblocks.h)
HATS = ("mode_start", "mode_end", "shot", "any_shot", "switch", "every", "seconds_left", "played", "ball_end",
        "drain", "timer_done", "combo", "game_mode")
OPS = ("start_mode", "light_mode", "unlight_mode", "end_mode", "add_time", "set_time", "multiball", "ball_save",
       "score", "set", "change", "set_hits", "timer_start", "timer_stop", "if", "words", "hud_text", "hud_counter",
       "hud_award", "jjp_title", "panel", "jjp_lamp", "jjp_lamp_fade", "jjp_lamp_off", "lights_off", "light_show",
       "light_show_off", "jjp_sound", "jjp_coil", "log", "sound", "music", "clip", "place_pass")
VALUES = ("num", "var", "hits", "scored", "total", "secs_left", "balls", "player", "timer_left", "combo_chain",
          "combo_steps", "op")
CONDS = ("cmp", "and", "or", "not", "running", "can_start", "lit", "stock", "played")
#: the game's places (the port's addr) a block needs; a game without one is offered no such block
NEEDS = {"drain": ("live_balls",), "multiball": ("ball_set", "live_balls"), "ball_save": ("save_add",),
         "balls": ("live_balls",), "music": ("music_off", "music_on"), "jjp_lamp_fade": ("lamp_colors",),
         "stock": ("tm_running",), "played": ("tm_running",),
         "game_mode": ("place",), "place_pass": ("place",)}     # PAD-2038: "place" = the game's mode starts found
#: the words of padmodes.cfg's block lines, in pbblocks.h's PB_W order (a test holds the two the same)
WORDS = ("start", "end", "shot", "anyshot", "switch", "every", "left", "played", "ballend", "drain", "timer", "combo",
         "startm", "endm", "addt", "sett", "setl", "mb", "save", "score", "set", "chg", "if", "gsnd", "lamp",
         "lampoff", "title", "coil", "log", "light", "unlight", "alloff", "fade", "show", "showoff", "sethits",
         "tstart", "tstop", "words", "hud", "ctr", "award", "panel", "snd", "music", "clip",
         "n", "v", "h", "sc", "tot", "sl", "b", "p", "tl", "cc", "cs", "o",
         "cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f",
         "place", "pass")                             # PAD-2038: last, so the others keep their numbers
ARITH = ("+", "-", "*", "/")
CMPS = ("<", "<=", "=", "!=", ">=", ">")
WHEN = {"running": 0, "idle": 1, "any": 2}
#: pbblocks.h's limits
VARS_MAX, SCRIPTS_MAX, FILES_MAX, STRIP_LAMPS, HELD_MAX, CODE_MAX = 32, 64, 16, 64, 64, 8192
SHOWS = 8
TEXT_MAX = 60
HOLD_MS = (100, 5000)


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
    if not (port or {}).get("game_mode_addr"):
        out["hats"] = [h for h in out["hats"] if h != "played"]
        out["conds"] = [c for c in out["conds"] if c not in ("played", "stock")]
    return out


# ============================================================================ names -> the game's numbers
def _lower(table):
    return {str(k).lower(): v for k, v in (table or {}).items()}


class _Names:
    def __init__(self, port):
        port = port or {}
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
    for s in J.normalize(program)["scripts"]:
        J._walk(s["do"], stmt, [])
    return out


def starts_itself(program):
    """It has a Start the mode or a Light the mode block: its start rule can be its own."""
    J = jb()
    got = []
    for s in J.normalize(program)["scripts"]:
        J._walk(s["do"], lambda b, _p: got.append(b.get("op")), [])
    return "start_mode" in got or "light_mode" in got


# ============================================================================ checks
def problems(program, names, port, files=None):
    """What stops this program playing on the game as it says: the Jersey Jack checks, then PB's own."""
    J = jb()
    prog = J.normalize(program)
    cat = catalogue(port)
    title = (port or {}).get("title", "this game")
    out = [p for p in J.problems(prog, names) if "a block this game cannot run" not in p]
    nm = _Names(port)
    placed = set()
    if len(prog["vars"]) > VARS_MAX:
        out.append("A mode has up to %d variables." % VARS_MAX)
    if len(prog["scripts"]) > SCRIPTS_MAX:
        out.append("A mode has up to %d scripts." % SCRIPTS_MAX)
    if len(files_used(prog)) > FILES_MAX:
        out.append("A mode's blocks play up to %d files of its own." % FILES_MAX)
    for si, s in enumerate(prog["scripts"]):
        h = s["hat"]
        where = "Script %d (%s)" % (si + 1, J.hat_words(h))
        if h["kind"] not in cat["hats"]:
            out.append("%s: %s cannot run this script" % (where, title))
        if h["kind"] == "played" and str(h.get("mode") or "").strip() and nm.game_mode(h.get("mode")) is None:
            out.append("%s: %s is not one of %s's own modes" % (where, h.get("mode"), title))
        if h["kind"] == "game_mode" and "game_mode" in cat["hats"]:
            n = place_of(h, port)
            if not n:
                out.append("%s: none of the game's modes is picked." % where)
            elif n in placed:
                out.append("%s: another script already runs in the place of the game's %s. Use one script for "
                           "each of the game's modes." % (where, n))
            placed.add(n)

        def stmt(b, _path, where=where):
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
    out += place_problems(prog)
    try:
        if len(" ".join(cfg_lines(prog, port, files_used(prog)))) // 2 > CODE_MAX:
            out.append("The program is too big for the game's runtime: split it into two modes.")
    except Exception:                                    # noqa: BLE001 - the problems above say why
        pass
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
        if k == "op":
            op = v.get("op") if v.get("op") in ARITH else "+"
            return "o %d %s %s" % (ARITH.index(op), self.val(v.get("a")), self.val(v.get("b")))
        return "n 0"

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
        if k == "played":
            g = self.nm.game_mode(c.get("mode"))
            return "pl %s" % g if g else "f"
        return "f"

    def has(self, b, key="value"):
        v = b.get(key)
        return ("1 %s" % self.val(v)) if isinstance(v, dict) else "0 n 0"

    def body(self, lst):
        out = [s for s in (self.stmt(b) for b in lst or []) if s]
        return " ".join(["%d" % len(out)] + out)

    def stmt(self, b):
        J, nm = self.J, self.nm
        op = (b or {}).get("op")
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
        if op == "ball_save":
            return "save %d" % max(0, J._int(b.get("seconds"), 10))
        if op == "score":
            return "score %s" % self.val(b.get("points"))
        if op in ("set", "change") and b.get("var") in self.var:
            return "%s %d %s" % ("set" if op == "set" else "chg", self.var[b["var"]],
                                 self.val(b.get("value" if op == "set" else "by")))
        if op == "if":
            return "if %s %s %s" % (self.cond(b.get("cond")), self.body(b.get("then")), self.body(b.get("else")))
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
        if k == "ball_end":
            return "ballend"
        if k == "drain":
            return "drain"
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


def cfg_lines(program, port, files):
    """The program -> padmodes.cfg's lines under its mode (*files*: its own, as files_used gives them, and copied
    beside the cfg as ``modes_<file>``)."""
    J = jb()
    prog = J.normalize(program)
    g = _Cfg(prog, port, files)
    scripts = []
    for s in prog["scripts"][:SCRIPTS_MAX]:
        h = g.hat(s["hat"])
        if h:
            scripts.append("bs %s %s" % (h, g.body(s["do"])))
    out = []
    if prog["vars"]:
        out.append("bvars %s" % " ".join("1" if v["reset"] == "kept" else "0" for v in prog["vars"][:VARS_MAX]))
    if prog.get("timers"):
        out.append("btimers %d" % min(J.MAX_TIMERS, len(prog["timers"])))
    out += ["bfile modes_%s" % f for f in files[:FILES_MAX]]
    if g.stock:
        gm = (port or {}).get("game_mode_addr") or {}
        out.append("bstock %s" % " ".join(g.nm.game_mode(n) for n in sorted(gm)))
    return out + scripts
