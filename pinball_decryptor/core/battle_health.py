"""PAD-2801 (DoomWalrus666: "have PAD auto calculate the variable health values per round"): how much health a Split
Flipper Battle's fighters need so that its end is close.

:func:`recommend` plays a few hundred matches with the battle's own settings and finds the health at which a fighter is
knocked out in :data:`TARGET` of them, or the most that still leaves them low (:data:`LOW`). What it plays by is the card's own battle (tools/spike2_emu/modes/sdk/battle_mode.c:
what is lit, the damage, the power bars, the abilities, the allies, the combos) and the made-up players and balls of the
desk (sdk/examples/battle_desk.c), paced from real matches. tests/test_pad2801_battle_health.py and
scripts/check_pad2801.py hold the two together: change a rule there and it changes here.

A health does not change what happens in a match, only who is still standing, so each match is played once and its blows
are then tried against any health. (Allies who come in on a low health are the exception: see :func:`_played`.)

Times are in ms, health and damage in tenths, as on the card. A *fight* is a dict:

    tour        each round has fighters and a full health of its own (the Battle Tournament)
    rounds      [{seconds, lit, count, every, balls, add_balls, add_at, bonus: [(how many, moves, every)] for 2x, 3x
                4x, swap (mask), swap_every, swap_first (0 or 1)}]
    min_rounds  the fewest the operator can choose
    sides       each player's shots, a mask; spin, bounce, reach: the spinners, the pop bumpers, all a ball can hit
    damage      a lit shot's; harm: [(mask, damage)] of the shots with their own
    fighters    each player's [(ability, its value, the damage that fills the power bar)]
    allies      each player's [(ability, its value, trigger, its value, uses)]
    combo       (on, how many each, percent back)
    can_freeze  False on a game that keeps its flippers: a freeze or Mind Control hits instead
"""
import random

#: the share of matches (in the tournament: of each round) somebody is knocked out in: he asked for 15 to 20 %
TARGET = 0.175
_BAND = (0.15, 0.175, 0.20)          # the answer is the mean over his band: steadier than its middle alone
#: ... and the most of a full health that is left on the mean at the end (normal battle, tournament round): "both players
#: should be getting low". A Blast takes a share of full health, so with strong ones no health brings the knockouts down
#: to his share, and asking for ever more only leaves everybody else nearly full
LOW = (0.40, 0.50)
MATCHES = 1000
HEALTH = (1, 1000)                   # what a health field takes (split_battle.HEALTH)

#: an average player, as the desk's: fitted to some 40 rounds of two people on a real machine (PAD-2791's log). They hit a
#: lit shot about ten times a minute each with one ball and more with more, and a multiplied one no more often than chance
AIM, DRAINS, CYCLE, CROWD = 0.62, 0.18, 2000.0, 0.4
REPEAT, GAP = 500, 3000              # battle_mode.c REPEAT_MS, ALLY_GAP_MS
_INF = float("inf")
_LOOKS = ("health", "behind", "ko")      # the allies whose trigger reads the health
_AIMS = [AIM * 0.93 ** max(0, n - 1) for n in range(9)]
_WAITS = [CYCLE * (1.0 + CROWD * max(0, n - 1)) for n in range(9)]
_BITS = {}


def _bits(mask):
    """The single bits of a mask."""
    got = _BITS.get(mask)
    if got is None:
        if len(_BITS) > 20000:
            _BITS.clear()
        got = _BITS[mask] = tuple(1 << i for i in range(mask.bit_length()) if mask >> i & 1)
    return got


class _Match:
    """One match played. ``rounds``: per round, per player, the blows in order as ``[damage, percent, percent back]``
    (a heal closes an entry); ``saves``: per round, the knockouts each player's ally still stops and the percent it gives
    back as it does; ``won``: who wins
    the combos (None: nobody). *full(k)*: the health it is played at, only asked for allies that look at it."""

    def __init__(self, f, rnd, full):
        self.f, self.rnd, self.full = f, rnd, full
        self.rounds, self.saves = [], []
        u, tour, n = rnd.random, f["tour"], len(f["rounds"])
        on, many, back = f["combo"]
        a, b = (int(u() * (many + 1)) for _ in range(2))
        self.won = None if not on or a == b or n < 2 else (0 if a > b else 1)
        self.back = back
        orders = [rnd.sample(x, len(x)) for x in f["fighters"]]
        self.fig = [x[0] for x in orders]
        self.ally = [rnd.choice(x) if x else None for x in f["allies"]]
        self.uses = [x[4] if x else 0 for x in self.ally]
        self.came = [-GAP, -GAP]
        self.armed = [True, True]
        self.hits = [0, 0]
        self.next_hits = [x[3] if x else 0 for x in self.ally]
        self.looks = any(x and x[2] in _LOOKS for x in self.ally)
        self.ko = [bool(x and x[2] == "ko") for x in self.ally]
        self.power = [0, 0]
        self.now = 0
        self.health = [full(0)] * 2 if self.looks else [0, 0]
        for k, r in enumerate(f["rounds"]):
            last = k == n - 1 and self.won is not None
            if tour:
                self.fig = [x[k % len(x)] for x in orders]
                self.power = [0, 0]
                if self.looks:
                    self.health = [full(k)] * 2
                if last:
                    self.power[self.won] = self.fig[self.won][2] * min(99, back) // 100
            elif last and self.looks:
                self.health[self.won] = min(full(k), self.health[self.won] + full(k) * back // 100)
            self.saves.append([(self.uses[s], self.ally[s][1] if self.ally[s][0] == "heal" else 0) if self.ko[s]
                               else (0, 0) for s in (0, 1)])
            self.at = k
            self.play(r)

    # ---- the rules (battle_mode.c)
    def shots(self, s):
        return self.f["sides"][s] & ~self.swap | (self.swap if self.holder == s else 0)

    def pick_group(self, s, g, avoid, fresh):
        want = self.r["bonus"][g][0]
        bon = self.bon[s]
        lit = self.lit[s] & ~(bon[g - 1] | bon[g - 2])
        if not want or not lit:
            bon[g] = 0
            return
        if want >= len(_bits(lit)):
            bon[g] = lit
            return
        got = 0 if fresh else bon[g] & lit & ~avoid
        while len(_bits(got)) < want:
            free = _bits(lit & ~got & ~avoid) or _bits(lit & ~got)
            got |= free[int(self.rnd.random() * len(free))]
        bon[g] = got

    def pick_bonus(self, s, fresh):
        if fresh:
            self.bon[s] = [0, 0, 0]
        if self.any_bonus:
            for g in (2, 1, 0):
                self.pick_group(s, g, 0, fresh)

    def pick_lit(self, s, fresh):
        r, mine = self.r, self.f["sides"][s] & ~self.swap
        held = self.swap if self.holder == s else 0
        bits = _bits(mine)
        n = len(bits)
        if r["lit"] == "all" or not n:
            self.lit[s] = mine | held
        else:
            want = min(n, r["count"] or 2)
            if r["lit"] == "rotate":
                if not fresh:
                    self.rot[s] = (self.rot[s] + want) % n
                got = (bits[(self.rot[s] + k) % n] for k in range(want))
            else:
                got = self.rnd.sample(bits, want)
            self.lit[s] = held | sum(got)
        self.pick_bonus(s, fresh)

    def lose(self, to, tenths, percent):
        """A blow on *to*: False through a shield."""
        if self.shield[to] > self.now:
            return False
        blow = self.out[to][-1]
        if self.ko[to] and (blow[0] or blow[1]):        # its ally may stop a knockout: blow by blow
            self.out[to].append([tenths, percent, 0])
        else:
            blow[0] += tenths
            blow[1] += percent
        if self.looks:
            full = self.full(self.at)
            self.health[to] = max(0, self.health[to] - tenths - full * percent // 100)
            if not self.health[to] and self.ko[to] and self.uses[to] > 0:
                self.health[to] = min(full, 10)
                if self.ally[to][0] == "heal":          # part of the save (_stands), so not a heal of its own
                    self.uses[to] -= 1
                    self.came[to] = self.now
                    self.health[to] = min(full, 10 + full * self.ally[to][1] // 100)
                else:
                    self.come(to)
        return True

    def ability(self, s, kind, value):
        now, until = self.now, self.now + value * 1000
        if kind == "blast":
            self.lose(1 - s, 0, value)
        elif kind in ("freeze", "mind"):
            if not self.f["can_freeze"]:
                self.lose(1 - s, 0, value * 2)
            elif kind == "freeze":
                self.freeze[s] = until
            else:
                self.mind[s] = until
        elif kind == "steal":
            self.steal[s] = until
        elif kind == "shield":
            self.shield[s] = until
        elif kind == "double":
            self.double[s] = until
        elif kind == "lightall":
            self.light[s] = until
        elif kind == "drain":
            self.power[1 - s] = 0
        elif kind == "heal":
            self.out[s][-1][2] += value
            self.out[s].append([0, 0, 0])
            if self.looks:
                full = self.full(self.at)
                self.health[s] = min(full, self.health[s] + full * value // 100)
        elif kind == "power":
            self.fill(s, self.fig[s][2] * value // 100)
        elif kind == "addball" and now < self.end:
            self.serve(value or 1)

    def fill(self, s, tenths):
        self.power[s] += tenths
        if self.power[s] >= self.fig[s][2]:
            self.power[s] = 0
            self.ability(s, self.fig[s][0], self.fig[s][1])

    def come(self, s):
        self.uses[s] -= 1
        self.came[s] = self.now
        self.ability(s, self.ally[s][0], self.ally[s][1])

    def allies(self):
        """What an ally's trigger says now (battle_mode.c ally_check)."""
        now = self.now
        for s in (0, 1):
            a = self.ally[s]
            if not a or self.uses[s] <= 0 or now - self.came[s] < GAP or a[2] == "ko":
                continue
            if a[2] in ("time", "action"):
                if now < self.next_ally[s]:
                    continue
                self.next_ally[s] = now + self.ally_wait(a)
            elif a[2] == "hits":
                if self.hits[s] < self.next_hits[s]:
                    continue
                self.next_hits[s] = self.hits[s] + a[3]
            else:
                full, h = self.full(self.at), self.health
                if not (h[s] * 100 < full * a[3] if a[2] == "health" else (h[1 - s] - h[s]) * 100 > full * a[3]):
                    self.armed[s] = True
                    continue
                if not self.armed[s]:
                    continue
                self.armed[s] = False
            self.come(s)

    def ally_wait(self, a):
        """A time ally's seconds; the Action button is pressed every half a minute or so (the desk's made-up players)."""
        return a[3] * 1000 if a[2] == "time" else 30000 * (0.45 + 1.1 * self.rnd.random())

    def hit(self, shot):
        now = self.now
        own = 0
        for mask, harm in self.f["harm"]:
            if mask & shot and harm > own:
                own = harm
        if not own:
            if now - self.seen.get(shot, -REPEAT) < REPEAT:
                return
            self.seen[shot] = now
            own = self.f["damage"]
        for s in (0, 1):
            if not shot & (self.shots(s) if self.light[s] > now else self.lit[s]):
                continue
            by = 1 - s if self.steal[1 - s] > now else s
            bon = self.bon[s]
            g = 2 if bon[2] & shot else 1 if bon[1] & shot else 0 if bon[0] & shot else -1
            x = (2 + g if g >= 0 else 1) * (2 if self.double[by] > now else 1)
            self.hits[by] += 1
            if self.lose(1 - by, own * x, 0):
                self.fill(by, own * x)
            if self.r["lit"] == "random":
                self.pick_lit(s, False)
            if g >= 0 and self.r["bonus"][g][1] in ("hit", "both"):
                self.pick_group(s, g, self.bon[s][g] & shot, False)

    # ---- the balls and the players (battle_desk.c)
    def serve(self, n):
        was, self.want = self.want, min(6, self.want + n)
        for i in range(was, self.want):
            self.side[i], self.spins[i] = 0, 0
            self.due[i] = self.now + 2500 + (i - was) * 1200

    def flip(self, i):
        u, now, f = self.rnd.random, self.now, self.f
        s, n = self.side[i], sum(1 for x in self.side[:self.want] if x >= 0)
        aim, aimed = _AIMS[n], u()
        if self.busy[s] > now:
            aim *= 0.35
        self.busy[s] = now + 700
        gone = False
        if self.freeze[1 - s] > now or self.mind[1 - s] > now:
            gone, aim = u() < 0.6, 0
        shot = 0
        if not gone:
            mine = self.shots(s) if self.light[s] > now else self.lit[s]
            if aimed < aim and mine:
                bon = self.bon[s]
                bits = _bits(mine)
                shot = bits[int(u() * len(bits))]
            elif u() < DRAINS:
                gone = True
            elif u() < 0.55 and f["reach"]:
                bits = _bits(f["reach"])
                shot = bits[int(u() * len(bits))]
        if gone:
            self.side[i] = -1
            self.due[i] = now + 5000 * (0.45 + 1.1 * u())
            return
        self.side[i] = 0 if u() < 0.5 else 1
        due = now + _WAITS[n] * (0.45 + 1.1 * u())
        if not shot:
            self.due[i] = due
            return
        self.shot[i], self.after[i] = shot, due + 500
        self.spins[i] = 4 + int(u() * 13) if shot & f["spin"] else 2 + int(u() * 5) if shot & f["bounce"] else 1
        self.due[i] = now + 30

    def ball(self, i):
        if self.spins[i]:
            self.spins[i] -= 1
            self.due[i] = (self.now + (260 if self.shot[i] & self.f["bounce"] else 90) if self.spins[i]
                           else max(self.now, self.after[i]))
            self.hit(self.shot[i])
        elif self.side[i] < 0:
            n = sum(1 for x in self.side[:self.want] if x >= 0)
            self.side[i] = 0 if self.rnd.random() < 0.5 else 1
            self.due[i] = self.now + _WAITS[n] * (0.45 + 1.1 * self.rnd.random())
        else:
            self.flip(i)

    def play(self, r):
        self.r, self.swap, self.holder = r, r["swap"], r["swap_first"]
        start = self.now = self.now + 5000
        end = self.end = start + r["seconds"] * 1000
        self.any_bonus = any(g[0] for g in r["bonus"])
        self.lit, self.bon, self.rot = [0, 0], [[0, 0, 0], [0, 0, 0]], [0, 0]
        self.freeze, self.steal, self.shield, self.double, self.light, self.mind = ([0, 0] for _ in range(6))
        self.out = [[[0, 0, 0]], [[0, 0, 0]]]
        self.seen, self.busy = {}, [0, 0]
        for s in (0, 1):
            self.pick_lit(s, True)
        self.side = [0 if self.rnd.random() < 0.5 else 1 for _ in range(6)]
        self.spins, self.shot, self.after = [0] * 6, [0] * 6, [0] * 6
        self.want = max(1, min(6, r["balls"]))
        self.due = [start + 2500 + i * 1200 if i < self.want else _INF for i in range(6)]
        self.next_ally = [start + self.ally_wait(a) if a and a[2] in ("time", "action") else _INF for a in self.ally]
        timed = any(a and a[2] in ("time", "action") for a in self.ally)
        # what happens on the round's own clock: [when, every, what]
        clock = []
        if r["lit"] != "all":
            clock.append([start + (r["every"] or 6) * 1000, (r["every"] or 6) * 1000, "lit"])
        for g, (many, moves, every) in enumerate(r["bonus"]):
            if many and moves in ("time", "both"):
                clock.append([start + every * 1000, every * 1000, g])
        if self.swap:
            clock.append([start + r["swap_every"] * 1000, r["swap_every"] * 1000, "swap"])
        if r["add_balls"]:
            clock.append([start + r["add_at"] * 1000, _INF, "balls"])
        due, any_ally = self.due, any(self.ally)
        while True:
            now = min(due)
            first = None
            for c in clock:
                if c[0] <= now:
                    now, first = c[0], c
            if timed:
                for s in (0, 1):
                    if self.uses[s] > 0 and self.next_ally[s] < now:
                        now, first = self.next_ally[s], "ally"
            if now >= end:
                break
            self.now = now
            if first is None:
                self.ball(due.index(now))
            elif first != "ally":
                first[0] += first[1]
                self.tick(first[2])
            if any_ally:
                self.allies()
        self.now = end
        self.rounds.append(self.out)

    def tick(self, what):
        if what == "lit":
            for s in (0, 1):
                self.pick_lit(s, False)
        elif what == "balls":
            self.serve(self.r["add_balls"])
        elif what == "swap":
            self.holder = 1 - self.holder
            for s in (0, 1):
                self.lit[s] = self.lit[s] & ~self.swap | (self.swap if self.holder == s else 0)
                self.bon[s] = [x & self.lit[s] for x in self.bon[s]]
                self.pick_bonus(s, False)
        else:
            for s in (0, 1):
                self.pick_group(s, what, self.bon[s][what], False)


# ---- a match against a health ------------------------------------------------------------------------------------

def _stands(blows, saves, full):
    """What is left of *full* after the blows (0: knocked out)."""
    h, (saves, again) = full, saves
    for tenths, percent, back in blows:
        h -= tenths + full * percent / 100.0
        if h <= 0:
            if saves <= 0:
                return 0
            saves -= 1
            h = min(full, 10 + full * again / 100.0)
        if back:
            h = min(full, h + full * back / 100.0)
    return h


def _needs(blows, saves, cap):
    """The most health a player is still knocked out with by *blows*; over *cap*: infinite."""
    if not saves[0] and not any(b[2] for b in blows):
        left = 1.0 - sum(b[1] for b in blows) / 100.0
        need = sum(b[0] for b in blows) / left if left > 0 else _INF
        return need if need <= cap else _INF
    lo, hi = 0.0, float(cap)
    if not _stands(blows, saves, hi):
        return _INF
    while hi - lo > 0.5 and hi - lo > 0.004 * hi:
        mid = (lo + hi) / 2.0
        if _stands(blows, saves, mid):
            hi = mid
        else:
            lo = mid
    return lo


def _so_far(m, n, s):
    """Player *s*'s blows in the normal battle's first *n* rounds, the combos' health back before the last of them."""
    blows = []
    for k in range(n):
        if k and k == n - 1 and m.won == s and m.back:
            blows.append([0, 0, m.back])
        blows.extend(m.rounds[k][s])
    return blows


def _quantile(needs, share):
    """The health that *share* of them fall short of."""
    at = (1.0 - share) * (len(needs) - 1)
    i = int(at)
    lo, hi = needs[i], needs[min(i + 1, len(needs) - 1)]
    return hi if hi == _INF else lo + (hi - lo) * (at - i)


def _close(fights, cap, low):
    """(the health, its share of knockouts) for *fights*: ``[((blows, saves) of player 1, of player 2)]``. In tenths of
    a whole number of points, at most *cap*; see :data:`TARGET` and :data:`LOW`."""
    needs = sorted(max(_needs(b, k, cap) for b, k in x) for x in fights)
    best = min(cap, sum(_quantile(needs, x) for x in _BAND) / len(_BAND))
    some = [y for x in fights[:400] for y in x]

    def left(full):
        return sum(_stands(b, k, full) for b, k in some) / full / len(some)

    def out(full):
        return sum(x >= full - 1e-6 for x in needs) / len(needs)

    down = max(10, int(best / 10.0) * 10)
    if best > 0 and left(best) > low:
        lo, hi = 0.0, best
        while hi - lo > 0.5 and hi - lo > 0.004 * hi:
            mid = (lo + hi) / 2.0
            if left(mid) > low:
                hi = mid
            else:
                lo = mid
        best = max(10, int(hi / 10.0 + 0.5) * 10)
    else:       # when every hit does the same, one point of health can be one hit more: the side nearer the target
        best = min((x for x in (down, down + 10) if x <= max(cap, down)), key=lambda x: abs(out(x) - TARGET))
    return best, out(best)


class Stopped(Exception):
    """A newer question came: this one's answer is not wanted any more."""


def _played(fight, matches, seed, full, stop):
    """*matches* matches. *full(k)* is the health the allies that look at it see."""
    out = []
    for i in range(matches):
        if stop is not None and stop():
            raise Stopped()
        out.append(_Match(fight, random.Random(seed * 1000003 + i), full))
    return out


def _tour_answer(fight, ms):
    """([each round's health], the one health for all of them, each round's share of knockouts) in tenths, as floats."""
    top, low = HEALTH[1] * 10, LOW[1]
    plays = [[tuple((m.rounds[k][s], m.saves[k][s]) for s in (0, 1)) for m in ms] for k in range(len(fight["rounds"]))]
    got = [_close(x, top, low) for x in plays]
    return [x for x, _ko in got], _close([x for p in zip(*plays) for x in p], top, low)[0], [k for _x, k in got]


def _total(ms, n):
    """(the normal battle's health, its share of knockouts) when *n* rounds are played."""
    return _close([tuple((_so_far(m, n, s), m.saves[0][s]) for s in (0, 1)) for m in ms], HEALTH[1] * 10 * n, LOW[0])


def _split(ms, totals):
    """Each round's health from the *totals* ``{rounds played: health}``: the rounds always played share theirs by what
    each does, a further one adds what it takes."""
    fewest, most = min(totals), max(totals)
    did = [1e-6 + sum(b[0] + totals[fewest] * b[1] / 100.0 for m in ms for side in m.rounds[k] for b in side)
           for k in range(fewest)]
    return ([totals[fewest] * x / sum(did) for x in did]
            + [max(0.0, totals[k] - totals[k - 1]) for k in range(fewest + 1, most + 1)])


def _whole(tenths, tour):
    """Whole health points; the normal battle's are rounded so that every total keeps its sum."""
    if tour:
        return [max(1, int(x / 10.0 + 0.5)) for x in tenths]
    out, run = [], 0.0
    for x in tenths:
        run += x / 10.0
        out.append(max(1, int(run + 0.5) - sum(out)))
    return out


def recommend(fight, matches=MATCHES, seed=1, stop=None):
    """``{"rounds": [each round's health], "single": one health for the whole battle (the tournament: for every round),
    "ko": the share of matches somebody is knocked out in, for each number of rounds from min_rounds up (the
    tournament: each round's),
    "capped": True when a health field can't hold enough}``, or None when a player has no shot to hit.

    The normal battle's rounds add up: whatever number of them the operator picks, from min_rounds up, their sum leaves
    both players low in the last. *stop()* true ends it with :class:`Stopped`."""
    if not fight["rounds"] or not all(fight["fighters"]):
        return None
    swaps = 0
    for r in fight["rounds"]:
        swaps |= r["swap"]
    if not all(s | swaps for s in fight["sides"]) or not (fight["damage"] or fight["harm"]):
        return None
    tour, n = fight["tour"], len(fight["rounds"])
    plays = range(min(n, max(1, fight["min_rounds"])), n + 1)
    # allies that look at the health change the match they are in: played without them for a first idea, then twice with
    # them at the health found before (the normal battle: for each number of rounds, as its health is another)
    steps = [(fight, matches)]
    if any(a[2] in _LOOKS for side in fight["allies"] for a in side):
        plain = dict(fight, allies=[[a for a in side if a[2] not in _LOOKS] for side in fight["allies"]])
        steps = [(plain, matches // 4), (fight, matches // 4), (fight, matches // 2)]
        if tour:                    # a save spent in one round is missing in the next: these take longer to settle
            steps[2:] = [(fight, matches // 2), (fight, matches)]
    rounds = totals = None
    for f, many in steps:
        if tour:
            at = rounds and [max(1, int(x)) for x in rounds]
            rounds, single, ko = _tour_answer(f, _played(f, many, seed, at and at.__getitem__, stop))
            continue
        if totals is None or f is not fight:
            ms = _played(f, many, seed, None, stop)
            got = {k: _total(ms, k) for k in plays}
        else:
            got = {}
            for k in plays:
                full = max(1, int(totals[k]))
                ms = _played(dict(f, rounds=f["rounds"][:k]), many, seed, lambda _k, full=full: full, stop)
                got[k] = _total(ms, k)
        totals = {k: x for k, (x, _ko) in got.items()}
        rounds, single, ko = _split(ms, totals), totals[n], [x for _t, x in got.values()]
    got = _whole(rounds, tour)
    one = max(1, int(single / 10.0 + 0.5))
    out = [min(HEALTH[1], x) for x in got]
    return {"rounds": out, "single": min(HEALTH[1], one), "ko": ko,
            "capped": max(got + [one]) > HEALTH[1]}
