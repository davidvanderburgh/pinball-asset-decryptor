"""PAD-664: a blocks mode played on the desk, to word its rules for the printable rules sheet.

The rules sheet (:mod:`.rules_sheet`) says how a mode starts (which shot, how many hits for the 1st, 2nd and 3rd
start) and what its stages ask for. A program says that only in its blocks, and the same rule is built many ways
(a hits count, a counter of its own, a light at a shot, a level that climbs), so instead of reading the blocks for
patterns the sheet PLAYS them: this module runs a program's hats and blocks the way its C does (variables and their
resets, timers in ms, the clock, a light at a shot, the shots it lights), and the sheet's player makes shots and
watches what happens - the hit that starts the mode, the stage it moves to, the shots it lights, the clock it sets.

PAD-1668: a Play video mode block plays the video mode as the machine does - over the mode, whose clock stands still
meanwhile - for its length (its phases' clocks, from its document when the sheet knows it; ``videos``), and ends it
with every phase won (the best case, which is what a rules sheet describes); its When it is over hat runs then and its
result values read that play.

Only what the rules depend on is modelled: no screens, sounds, lights shows or mechanisms (their blocks do nothing
here). One player, one ball at a time unless a Multiball block serves more. Everything is integer arithmetic, as the
C's is (a division by 0 is 0).
"""
from __future__ import annotations

from . import block_modes as BM


#: blocks run for one event at most (a program that loops through its timers is cut off, never hangs the app)
STEP_LIMIT = 20000


def div0(a, b):
    """a / b as the C divides: the fraction dropped toward zero, 0 for a 0 divisor (whole numbers all the way: a
    float loses the low bits of a big one)."""
    if not b:
        return 0
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def shl0(a, b):
    """a << b in 64 signed bits: what falls off the top is gone, and a count outside 0 to 63 gives 0."""
    if not 0 <= b <= 63:
        return 0
    v = (a << b) & 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v >> 63 else v


#: PAD-2267: the bit operators, as the C runs them
BIT_OPS = {"&": lambda a, b: a & b, "|": lambda a, b: a | b, "^": lambda a, b: a ^ b, "&~": lambda a, b: a & ~b,
           "<<": shl0, ">>": lambda a, b: a >> b if 0 <= b <= 63 else 0}


class Sim:
    """One game of one blocks program. ``stock``: one of the game's own modes runs (the "stock" condition)."""

    def __init__(self, program, videos=None):
        self.p = program = BM.MY.expand(program)            # PAD-2711: each block of the user's own as its stack
        self.videos = dict(videos or {})   # PAD-1668: {name: {"phases": n, "seconds": s}} of the project's video modes
        self.video_due = {}                # name -> the ms its play is over
        self.video_res = {}                # name -> its last play's results (BM.VIDEO_RESULTS)
        self.scripts = [s for s in program.get("scripts") or [] if isinstance(s, dict)]
        self.var_reset = {}
        self.var_start = {}             # PAD-2266: where each starts (0 when it does not say)
        for v in program.get("vars") or []:
            if isinstance(v, dict) and v.get("name"):
                self.var_reset[v["name"]] = v.get("reset") or "mode"
                self.var_start[v["name"]] = BM.BV.start(v, BM.NUMBER_MAX) or 0
        self.vars = dict(self.var_start)
        self.hits = {}
        self.online = {}                # PAD-1479: the game's online co-op counts
        self.mode_hits = {}             # PAD-721: made while it runs, since it started
        self.timers = {}                # name -> due ms
        self.now = 0
        self.running = self._ending = False
        self.lit = None                 # the shot the mode is lit at
        self.drops_down = set()         # PAD-2739: the drop targets that are down, (bank, target); all start up
        self.drops_knocked = set()      # the banks a block knocked down, "*" = every one
        self.lit_shots = {}             # shot -> pattern, while the mode runs
        self.clock = 0                  # ms left on the mode's clock
        self.has_clock = int(program.get("seconds") or 0) > 0   # 0 seconds: no clock, it runs until a block ends it
        self.balls = 1
        self.stock = False
        self.points = 0
        self.scored = 0
        self.starts = 0
        self.ends = 0
        self.ended_by = None            # the End the mode block that ended it
        self.ended_how = ""             # "time", "block" (an End the mode block), "drain"
        self.hud = {"title": "", "line": ""}
        self.events = []                # (kind, detail) of everything the sheet's player looks at
        self._every = {}                # hat index -> next due ms
        self._steps = 0
        self.combo_at = {}              # PAD-708: each combo's shots made so far, and when the last was
        self.chain = 0                  # PAD-708: the combos in a row
        self.chain_at = None            # ... when the last was made, and its window
        self.chain_ms = 0
        # PAD-2234: the variables a When a variable changes hat watches, and their values as last seen
        self.watched = sorted({(s.get("hat") or {}).get("var") for s in self.scripts
                               if (s.get("hat") or {}).get("kind") == "var_changed"} - {None, ""})
        self.vc_last = {}
        self.new_game()

    # ---------------------------------------------------------------- the game around the mode
    def copy(self):
        """The game as it stands, to try a shot on (the program itself is shared, never copied)."""
        out = Sim.__new__(Sim)
        out.__dict__.update(self.__dict__)
        for key in ("vars", "hits", "mode_hits", "timers", "lit_shots", "hud", "_every", "video_due", "video_res",
                    "vc_last"):
            setattr(out, key, dict(getattr(self, key)))
        out.events = list(self.events)
        out.drops_down, out.drops_knocked = set(self.drops_down), set(self.drops_knocked)
        out.combo_at = dict(self.combo_at)
        return out

    def new_game(self):
        for name, reset in self.var_reset.items():
            if reset not in ("saved", "saved_all"):     # PAD-1402: kept between games
                self.vars[name] = self.var_start[name]
        self.new_ball()

    def new_ball(self):
        if self.running and self.p.get("ends_on_drain", True):    # PAD-708: as the C (a mode may run on)
            self.end("drain")
        for name, reset in self.var_reset.items():
            if reset == "ball":
                self.vars[name] = self.var_start[name]
        self.hits = {}
        self.timers = {}
        self.balls = 1
        self.combo_clear()
        self._vc_sync()

    # ---------------------------------------------------------------- PAD-2234: a variable that changes, as the C
    def _vc_sync(self):
        """A starting value is no change: take the watched variables in as they are."""
        self.vc_last = {name: self.vars.get(name, 0) for name in self.watched}

    def _vc_poll(self):
        """Each watched variable that changed since last seen runs its scripts once (taken in first, as the C)."""
        if not self.watched:
            return
        now = {name: self.vars.get(name, 0) for name in self.watched}
        hit = {name for name in self.watched if now[name] != self.vc_last.get(name, 0)}
        self.vc_last = now
        for s in self.scripts:
            h = s.get("hat") or {}
            if h.get("kind") != "var_changed" or h.get("var") not in hit or not self._when(h):
                continue
            if h.get("test") == "any" or now[h["var"]] == _num(h.get("value"), None):
                self.run(s.get("do"))

    # ---------------------------------------------------------------- PAD-708: combos, as the C judges them
    def combo_clear(self):
        self.combo_at = {}                      # script index -> (shots made so far, ms the last was made)
        self.chain, self.chain_at = 0, None

    @staticmethod
    def _step_is(step, name, lit):
        if isinstance(step, list):
            return name in step[:BM.COMBO_ALTS_MAX]
        return (step == BM.COMBO_ANY and not BM.is_cabinet(name)) or (step == BM.COMBO_LIT and name in lit) or step == name

    def combo_steps(self, hat):
        """A combo's shots made so far (combo_made_so_far in the C)."""
        for i, s in enumerate(self.scripts):
            if s.get("hat") is hat:
                at, last = self.combo_at.get(i, (0, 0))
                return at if at and self.now - last <= BM.combo_ms(hat) else 0
        return 0

    def in_row(self):
        if self.chain_at is None or self.now - self.chain_at > self.chain_ms:
            return 0
        return self.chain

    def _combo_shot(self, name, was):
        """The combos this shot makes (their When holding), as the C's combo_shot."""
        lit = set(self.lit_shots)
        fired, win = set(), 0
        for i, s in enumerate(self.scripts):
            h = s.get("hat") or {}
            steps = BM.combo_steps(h)[:BM.COMBO_STEPS_MAX]
            if h.get("kind") != "combo" or not self._when(h, was) or len(steps) < 2:
                continue
            ms = BM.combo_ms(h)
            at, last = self.combo_at.get(i, (0, 0))
            if at and self.now - last > ms:
                at = 0
            first = self._step_is(steps[0], name, lit)
            if self._step_is(steps[at], name, lit):
                at, last = at + 1, self.now
                if at == len(steps):
                    fired.add(i)
                    win = max(win, ms)
                    at = 1 if first else 0
            elif first:
                at, last = 1, self.now
            self.combo_at[i] = (at, last)
        if fired:
            self.chain = self.in_row() + 1
            self.chain_at, self.chain_ms = self.now, win
            self.events.append(("combo", self.chain))
        return fired

    def shot(self, name):
        """The player makes ``name``. Returns True when the mode started on it."""
        before = self.starts
        was_lit = self.lit                      # a light this shot puts on waits for the next
        self._steps = 0
        self.hits[name] = self.hits.get(name, 0) + 1
        if self.running:                        # PAD-721: made while it runs, since it started
            self.mode_hits[name] = self.mode_hits.get(name, 0) + 1
        was = self.running                      # PAD-708: judged by the mode's state before the shot, as the C
        fired = self._combo_shot(name, was)     # ... and its combos before any script runs
        for i, s in enumerate(self.scripts):
            h = s.get("hat") or {}
            if h.get("kind") == "shot" and h.get("shot") == name and self._when(h, was) \
                    or h.get("kind") == "any_shot" and not BM.is_cabinet(name) and self._when(h, was) \
                    or h.get("kind") == "switch" and self._when(h, was):   # PAD-675: a shot's switch too
                self.run(s.get("do"))
            elif h.get("kind") == "combo" and i in fired:
                self.events.append(("combo_made", i))
                self.run(s.get("do"))
        if not self.running and was_lit == name and self.lit == name:
            self.start()
        self._vc_poll()                         # PAD-2234: the C looks at the next moment
        return self.starts > before

    def drop_hit(self, what, target=1):
        """PAD-2789: the ball knocks down target ``target`` of bank ``what``; one already down cannot be hit."""
        if self.drop_state(what, target) == "down":
            return
        self.drops_down.add((what, target))
        self._steps = 0
        was = self.running
        for s in self.scripts:
            h = s.get("hat") or {}
            if h.get("kind") == "drop_hit" and BM.drop_bank(h) in ("*", what) and self._when(h, was):
                self.run(s.get("do"))
        self._vc_poll()

    def switches(self, n=1):
        """PAD-675: ``n`` playfield switch hits that are no shot (a slingshot, a pop)."""
        for _ in range(int(n)):
            self._steps = 0
            for s in self.scripts:
                h = s.get("hat") or {}
                if h.get("kind") == "switch" and self._when(h):
                    self.run(s.get("do"))
            self._vc_poll()                     # PAD-2234

    def advance(self, ms):
        """``ms`` of the game go by: timers run out, Every hats tick, the clock runs down."""
        end = self.now + ms
        while True:
            due = []
            for name, at in self.timers.items():
                due.append((at, 0, name))
            for name, at in self.video_due.items():      # PAD-1668
                due.append((at, 3, name))
            if self.running:
                for i, at in self._every.items():
                    due.append((at, 1, i))
                if self.has_clock:
                    due.append((self.now + self.clock, 2, None))
            due = [d for d in due if d[0] <= end]
            if not due:
                break
            at, kind, what = min(due, key=lambda d: (d[0], d[1]))
            self._tick_clock(at)
            self._steps = 0
            if kind == 0:
                del self.timers[what]
                for s in self.scripts:
                    h = s.get("hat") or {}
                    if h.get("kind") == "timer_done" and h.get("timer") == what:
                        self.run(s.get("do"))
            elif kind == 3:                                # PAD-1668: the video mode is over
                del self.video_due[what]
                n = int((self.videos.get(what) or {}).get("phases") or 2)
                self.video_res[what] = {"played": 1, "won": 1, "phases_won": n, "phases_lost": 0,
                                        "won_mask": (1 << n) - 1}
                self.events.append(("video_done", what, n))
                for sc in self.scripts:
                    h = sc.get("hat") or {}
                    if h.get("kind") == "video_done" and h.get("video") == what:
                        self.run(sc.get("do"))
            elif kind == 1:
                h = self.scripts[what].get("hat") or {}
                self._every[what] = at + max(1, int(_num(h.get("seconds"), 1) * 1000))
                self.run(self.scripts[what].get("do"))
            else:
                self.end("time")
            self._vc_poll()                         # PAD-2234
        self._tick_clock(end)

    def _tick_clock(self, at):
        if at <= self.now:
            return
        if self.running and self.has_clock:
            before = self.clock
            self.clock = max(0, self.clock - (at - self.now))
            for s in self.scripts:
                h = s.get("hat") or {}
                if h.get("kind") == "seconds_left":
                    mark = int(_num(h.get("seconds"), 0) * 1000)
                    if before > mark >= self.clock:
                        self.run(s.get("do"))
        self.now = at

    def _when(self, hat, running=None):
        w = hat.get("when") or "any"
        return w == "any" or (w == "running") == (self.running if running is None else running)

    # ---------------------------------------------------------------- the mode
    def can_start(self):
        if self.running:
            return False
        if self.p.get("wait_multiball") and (self.stock or self.balls > 1):
            return False
        if self.p.get("game_modes") in ("block", "give_way") and self.stock:
            return False
        return True

    def start(self):
        if not self.can_start():
            return
        self.running = True
        self.lit = None
        self.starts += 1
        self.clock = int(self.p.get("seconds") or 0) * 1000
        self.lit_shots = {}
        self.scored = 0
        self.mode_hits = {}
        self.points = 0
        self.hud = {"title": "", "line": ""}
        self.combo_clear()                      # PAD-708
        for name, reset in self.var_reset.items():
            if reset == "mode":
                self.vars[name] = self.var_start[name]
        self._every = {i: self.now + max(1, int(_num((s.get("hat") or {}).get("seconds"), 1) * 1000))
                       for i, s in enumerate(self.scripts) if (s.get("hat") or {}).get("kind") == "every"}
        self.events.append(("start", self.starts))
        for s in self.scripts:
            if (s.get("hat") or {}).get("kind") == "mode_start":
                self.run(s.get("do"))
        self._vc_sync()                         # PAD-2234: the values it starts with are no change

    def end(self, how):
        if not self.running:
            return
        self.running = False
        self.ends += 1
        self.ended_how = how
        self.events.append(("end", how))
        self._ending = True
        for s in self.scripts:
            if (s.get("hat") or {}).get("kind") == "mode_end":
                self.run(s.get("do"))
        self._ending = False
        self.combo_clear()                      # PAD-708
        self.lit_shots = {}
        self.balls = 1

    # ---------------------------------------------------------------- the blocks
    def run(self, stack):
        for b in stack or []:
            if not isinstance(b, dict):
                continue
            self._steps += 1
            if self._steps > STEP_LIMIT:
                return
            op = b.get("op")
            if op == "if":
                if self.cond(b.get("cond")):
                    self.run(b.get("then"))
                elif b.get("else") is not None:
                    self.run(b.get("else"))
            elif op in ("start_mode", "end_mode") and b.get("mode"):   # PAD-2240: another of your modes, not here
                self.events.append(("asks", b["mode"], "start" if op == "start_mode" else "end"))
            elif op == "start_mode":
                self.start()
            elif op == "end_mode":
                if self.running:
                    self.ended_by = b           # PAD-2554: which one, so a finish is told from the others
                self.end("block")
            elif op == "place_pass":
                pass                            # PAD-2005: the desk has no game modes to hand back to
            elif op in ("score", "score_weapon"):       # PAD-2579: a JJP weapon multiplies by 1 here
                if self.running or self._ending:        # PAD-2607: what its end pays is in its total, as on the machine
                    self.points += self.val(b.get("points"))
                    self.scored += 1
                self.events.append(("score", self.val(b.get("points"))))
            elif op == "set":
                self.vars[b.get("var")] = self.val(b.get("value"))
            elif op == "change" and BM.BC.as_set(b) is not None:               # PAD-2235: - * / as a Set
                self.vars[b.get("var")] = self.val(BM.BC.as_set(b))
            elif op == "change":
                self.vars[b.get("var")] = self.vars.get(b.get("var"), 0) + self.val(b.get("by"))
            elif op == "set_hits":
                self.hits[b.get("shot")] = max(0, self.val(b.get("value")))
            elif op == "online_add":                    # PAD-1479: online co-op
                name, n = b.get("count"), self.val(b.get("by"))
                self.online[name] = self.online.get(name, 0) + n
                self.events.append(("online", name, n))
            elif op == "light_shot":
                shot = b.get("shot")
                if shot:
                    if b.get("pattern") == "off":
                        self.lit_shots.pop(shot, None)
                    else:
                        self.lit_shots[shot] = b.get("pattern") or "solid"
            elif op == "lights_off":
                if b.get("shot") == "*":
                    self.lit_shots = {}
                elif b.get("shot"):
                    self.lit_shots.pop(b.get("shot"), None)
            elif op == "add_time":
                if self.running and self.has_clock:
                    self.clock += self.val(b.get("seconds")) * 1000
            elif op == "set_time":
                if self.running and self.has_clock:
                    ms = self.val(b.get("seconds")) * 1000
                    self.clock = max(self.clock, ms) if b.get("at_least") else ms
                    self.events.append(("clock", ms // 1000, bool(b.get("at_least"))))
            elif op == "drop":                          # PAD-2681 / PAD-2739: the drops conditions see it
                what = b.get("what") or "*"
                if b.get("to") == "down":
                    self.drops_knocked.add(what)
                elif what == "*":
                    self.drops_knocked.clear()
                    self.drops_down.clear()
                else:
                    self.drops_knocked.discard(what)
                    self.drops_down = {t for t in self.drops_down if t[0] != what}
            elif op == "ball_save":
                self.events.append(("ball_save", b.get("seconds")))
                self.ball_save_on = True
            elif op == "ball_save_stop":        # PAD-2743
                self.events.append(("ball_save_stop", None))
                self.ball_save_on = False
            elif op == "multiball":
                try:
                    nb = self.val(b.get("balls")) if isinstance(b.get("balls"), dict) else int(b.get("balls") or 1)
                    self.balls = max(self.balls, max(2, min(6, nb)))   # PAD-1668: a worked-out count, as the C keeps it
                except (TypeError, ValueError):
                    pass
                self.events.append(("multiball", self.balls))
            elif op == "video_play":                       # PAD-1668: the video mode plays over the mode
                name = b.get("video")
                if name and name not in self.video_due:
                    secs = int((self.videos.get(name) or {}).get("seconds") or 60)
                    self.video_due[name] = self.now + secs * 1000
                    if self.running and self.has_clock:
                        self.clock += secs * 1000          # the mode stands still under it
                    self.events.append(("video", name, secs))
            elif op == "timer_start":
                ms = max(0, self.val(b.get("ms")))
                self.timers[b.get("timer")] = self.now + max(1, ms)
                self.events.append(("timer", b.get("timer"), ms))
            elif op == "timer_stop":
                self.timers.pop(b.get("timer"), None)
            elif op == "hud_text":
                which = "title" if b.get("which") == "title" else "line"
                self.hud[which] = str(b.get("text") or "")
                self.events.append(("hud_" + which, self.hud[which]))
            elif op == "hud_award":
                self.events.append(("award", str(b.get("text") or "")))
            elif op == "light_mode":
                if not self.running and b.get("shot"):
                    self.lit = b.get("shot")
                    self.events.append(("lit", self.lit))
            elif op == "unlight_mode":
                if not b.get("mode"):
                    self.lit = None

    def val(self, e, _asked=False):
        if not isinstance(e, dict):
            return _num(e, 0)
        k = e.get("k")
        if k == "num":
            return _num(e.get("v"), 0)
        if k == "var":
            return self.vars.get(e.get("name"), 0)
        if k == "hits":
            return self.hits.get(e.get("shot"), 0)
        if k == "mode_hits":
            return self.mode_hits.get(e.get("shot"), 0)
        if k == "scored":
            return self.scored
        if k == "total":
            return self.points
        if k == "secs_left":
            return self.clock // 1000 if self.running and self.has_clock else 0
        if k == "balls":
            return self.balls
        if k == "video_result":                 # PAD-1668: the last play of that video mode (0s before one)
            r = self.video_res.get(e.get("video")) or {}
            if e.get("what") == "phase_won":
                return (int(r.get("won_mask", 0)) >> max(0, int(_num(e.get("phase"), 1)) - 1)) & 1
            return int(r.get(e.get("what"), 0))
        if k in ("player", "weapon_mult"):
            return 1
        if k == "women_mult":                   # PAD-889: the game's Bond Women multiplier (1: none runs)
            return getattr(self, "women_mult", 1)
        if k == "timer_left":
            at = self.timers.get(e.get("timer"))
            return max(0, at - self.now) if at is not None else 0
        if k == "combo_chain":                  # PAD-708
            return self.in_row()
        if k == "combo_steps":
            name = str(e.get("combo") or "").strip().lower()
            for s in self.scripts:
                h = s.get("hat") or {}
                if h.get("kind") == "combo" and str(h.get("name") or "").strip().lower() == name:
                    return self.combo_steps(h)
            return 0
        if k == "op":
            a, b = self.val(e.get("a")), self.val(e.get("b"))
            op = e.get("op")
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                return div0(a, b)
            if op in BIT_OPS:                       # PAD-2267
                return BIT_OPS[op](a, b)
            return 0
        if _asked:                              # PAD-2041: a kind neither knows (another maker's) is 0, not a loop
            return 0
        return 1 if self.cond(e) else 0

    def drop_state(self, what, target=0):
        """PAD-2739: "up", "some" or "down". A bank counts as all down only when a block knocked it down (the desk does
        not know how many targets it has); put (bank, target) in ``drops_down`` to knock one down."""
        if what in self.drops_knocked or "*" in self.drops_knocked:
            return "down"
        if target:
            return "down" if (what, target) in self.drops_down else "up"
        if what == "*":
            return "some" if self.drops_down or self.drops_knocked else "up"
        return "some" if any(b == what for b, _t in self.drops_down) else "up"

    def cond(self, e):
        if not isinstance(e, dict):
            return False
        k = e.get("k")
        if k == "cmp":
            a, b = self.val(e.get("a")), self.val(e.get("b"))
            return {"<": a < b, "<=": a <= b, "=": a == b, "!=": a != b, ">=": a >= b,
                    ">": a > b}.get(e.get("op"), False)
        if k == "and":
            return self.cond(e.get("a")) and self.cond(e.get("b"))
        if k == "or":
            return self.cond(e.get("a")) or self.cond(e.get("b"))
        if k == "not":
            return not self.cond(e.get("a"))
        if k == "running":
            return self.running
        if k == "stock":
            return self.stock
        if k == "can_start":
            return self.can_start()
        if k == "lit":
            return self.lit is not None
        if k == "lamp_fitted":                  # PAD-2579: every lamp is there here
            return True
        if k == "ball_save_on":                 # PAD-2743
            return bool(getattr(self, "ball_save_on", False))
        if k == "drops":                        # PAD-2739
            return self.drop_state(e.get("what") or "*", e.get("target") or 0) == e.get("state")
        if k == "shields_away":
            return bool(getattr(self, "shields_away", False))
        return bool(self.val(e, _asked=True))


def _num(v, default):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return int(v)
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def walk(stack):
    """Every block of a stack, the ones inside an If's branches too."""
    for b in stack or []:
        if not isinstance(b, dict):
            continue
        yield b
        if b.get("op") == "if":
            yield from walk(b.get("then"))
            yield from walk(b.get("else"))


def walk_value(e):
    """Every value and condition inside ``e``."""
    if not isinstance(e, dict):
        return
    yield e
    for key in ("a", "b", "cond"):
        yield from walk_value(e.get(key))
