"""League night (PAD-2340): players, rounds and standings, with the scores taken from the machines' score feeds.

One :class:`Night` holds a night and has no screen, network or maker in it. A *match* is 2 to 4 people playing ONE game
together on one machine, in the order the night draws, so a machine's next finished-game report (docs: the SDK's score
feed, the same from every maker) holds every score of the match in that order. Nobody types a score or logs in.

    groups  Match play: each round everyone plays one game; points by place; the next round is drawn by itself
    pairs   Everyone plays everyone once, two at a time, one point a win
    best    Fixed groups go round all machines; per machine the best score gets 100 points, then 90, 85, 84, 83 ...
    knockout  Two play, the higher score goes on, until one is left (PAD-2549). A match is drawn as soon as both its
            players are known, so a later round starts while an earlier one is still played
    golf    Pin-golf: fixed groups go round all machines, each with a target score; the fewest balls to reach them wins.
            A report has final scores only, so the ball comes from the live events of the game (:meth:`Night._aim`)

The standings are always worked out from the scores, never kept. :meth:`Night.keep` is plain JSON and
:meth:`Night.load` checks every field of it. Not thread-safe: the app calls it on one thread (webui/league_host.py)."""

import random
import re
import time
from fractions import Fraction

from .phone_page import GAME_SILENT, _scores, _whole, _words

FORMATS = ("groups", "pairs", "best", "knockout", "golf")
#: the formats where the same groups go round all machines
ROUND_ALL = ("best", "golf")
MOST_PLAYERS, MOST_MACHINES, MOST_ROUNDS = 32, 16, 20
MOST_NAME, MOST_OTHERS, MOST_HEARD, MOST_SEEN = 24, 10, 16, 40
MOST_SCORE = 2 ** 64
MOST_BALLS = 10
#: a round with more winners than this has no moment on the TV: it would take too long
MOST_WON = 4
GROUP_POINTS = {4: (7, 5, 3, 1), 3: (7, 4, 1), 2: (7, 1)}
#: a report of one of these is not each player's own standard game
OTHER_GAMES = ("cooperation", "team", "challenge", "timed")

NOT_IN_NIGHT = "This machine is not in the night."
ALL_PLAYED = "No match was waiting on this machine."
STILL_PLAYING = "A player of this machine's next match was still in another match."
NOT_STANDARD = "It was not a standard game, so its scores can't be compared."
TIE = "It was a tie, and one of them has to win. Play it again."
UNSURE = "It did not say on which ball %s reached the target. Type the balls in."
NO_BALLS = "This game did not say on which ball the target was reached. Type the balls into the match."


class LeagueError(ValueError):
    """What can't be done, said for the person at the computer."""


def best_points(place):
    """Points for *place* (1 = first) on one machine."""
    return {1: 100, 2: 90, 3: 85}.get(place, max(0, 88 - place))


def _plain(text):
    return re.sub(r"[\W_]+", "", text).casefold()


def base_game(game):
    """The game's title without its version: ``Godzilla LE 1.16`` -> ``Godzilla LE``."""
    return re.sub(r"\s+v?\d+(\.\d+)+\S*$", "", game).strip() or game


def title_of(game):
    """A game's name without its model and spelling, as machines are told apart by."""
    return _plain(base_game(game))


def _sizes(n, count):
    return [n // count + (1 if i < n % count else 0) for i in range(count)]


def _places(scores):
    """Each score's place, 1 the highest; equal scores share one."""
    return [1 + sum(1 for other in scores if other > s) for s in scores]


def _bracket_order(size):
    """Where the 1st, 2nd, 3rd ... of a draw stand in a bracket of *size*, so that the byes (the last ones) never meet."""
    order = [0]
    while len(order) < size:
        order = [x for i in order for x in (i, 2 * len(order) - 1 - i)]
    return order


def _points_text(value):
    return "%d" % value if value == int(value) else "%.1f" % value


class Night:
    def __init__(self, rng=None, clock=time.monotonic):
        self._rng, self._clock = rng or random.Random(), clock
        self.name, self.format, self.rounds_wanted, self.state = "League night", "groups", 4, "setup"
        self.players, self.machines, self.rounds, self.others = [], [], [], []
        self.golf_balls = 3
        #: a knockout's players in bracket order, None beside whoever has no first match
        self.seats = []
        self._seen, self._next = [], 1
        #: not kept: machines that posted and are not in the night, addresses heard from, games being played
        self.heard, self._alive, self._live, self._over = {}, set(), {}, {}

    # ------------------------------------------------------------------------------------------------ small things
    def _id(self):
        self._next += 1
        return self._next - 1

    def _find(self, rows, ident, what):
        for row in rows:
            if row["id"] == ident:
                return row
        raise LeagueError("That %s is not in the night any more." % what)

    def player(self, ident):
        return self._find(self.players, ident, "player")

    def machine(self, ident):
        return self._find(self.machines, ident, "machine")

    def matches(self):
        """Every match, in the order they are to be played. In a knockout that is the order they were drawn in: a match
        of an earlier round that is drawn later must not come before the one that is on its machine."""
        out = [m for r in self.rounds for m in r]
        return sorted(out, key=lambda m: m["id"]) if self.format == "knockout" else out

    def match(self, ident):
        return self._find(self.matches(), ident, "match")

    def active(self):
        return [p for p in self.players if not p["out"]]

    def in_use(self):
        """The machines that take a part in the draw."""
        return [m for m in self.machines if not m["out"]]

    def has_scores(self):
        return any(m["scores"] for m in self.matches())

    def _started(self, p):
        return p["id"] in self.seats or any(p["id"] in m["players"] for m in self.matches())

    # ------------------------------------------------------------------------------------------------ setting it up
    def set_name(self, name):
        self.name = _words(name, 40) or "League night"

    def set_format(self, fmt):
        if self.state != "setup" or fmt not in FORMATS:
            raise LeagueError("The format can only be changed before the night starts.")
        self.format = fmt

    def set_rounds(self, n):
        """How many rounds match play has. More than were played goes on with a night that was over."""
        n = _whole(n, MOST_ROUNDS)
        if not n:
            raise LeagueError("Pick 1 to %d rounds." % MOST_ROUNDS)
        if n < len(self.rounds):
            raise LeagueError("Round %d is drawn already." % len(self.rounds))
        self.rounds_wanted = n
        self._go_on()

    def set_balls(self, n):
        """How many balls a game of pin-golf has. A target not reached counts one more."""
        if self.state != "setup":
            raise LeagueError("The balls can only be changed before the night starts.")
        if not _whole(n, MOST_BALLS):
            raise LeagueError("Pick 1 to %d balls." % MOST_BALLS)
        self.golf_balls = n

    def set_target(self, ident, score):
        """A machine's target score in pin-golf, a number or its digits as text; 0 or "" for none yet."""
        m = self.machine(ident)
        if isinstance(score, str) and re.fullmatch("[0-9]{0,20}", score):
            score = int(score or 0)
        if _whole(score, MOST_SCORE) is None:
            raise LeagueError("Type the target as a whole number.")
        if score == m["target"]:
            return
        if self.state != "setup" and self.format == "golf":
            if any(x["scores"] and x["machine"] == ident for x in self.matches()):
                raise LeagueError("%s was played with this target already." % m["name"])
            if not score:
                raise LeagueError("Give every machine a target score.")
        m["target"] = score
        # what was worked out for the old target says nothing about the new one
        if ident in self._live:
            self._live[ident]["aim"] = {}
        for o in self.others:
            if o["machine"] == m["name"]:
                o["balls"] = None

    def add_players(self, names):
        """Add each of *names*; the ones added. A name that is there already is left out, unless it is the only one."""
        if self.state != "setup" and self.format != "groups":
            raise LeagueError("Everyone's matches are drawn already, so nobody can join this format now.")
        if self.state == "done":
            raise LeagueError("The night is over. Start a new night to add players.")
        names = [n for n in (_words(n, MOST_NAME) for n in names) if n]
        added = []
        for name in names:
            old = next((p for p in self.players if p["name"].casefold() == name.casefold()), None)
            if old is not None and old["out"]:
                old["out"] = False                          # came back
            elif old is not None:
                if len(names) == 1:
                    raise LeagueError("%s is on the list already." % old["name"])
                continue
            elif len(self.players) >= MOST_PLAYERS:
                raise LeagueError("A night has %d players at most." % MOST_PLAYERS)
            else:
                self.players.append({"id": self._id(), "name": name, "out": False})
            added.append(name)
        return added

    def rename_player(self, ident, name):
        p, name = self.player(ident), _words(name, MOST_NAME)
        if not name:
            return
        if any(q is not p and q["name"].casefold() == name.casefold() for q in self.players):
            raise LeagueError("%s is on the list already." % name)
        p["name"] = name

    def remove_player(self, ident):
        """Take a player out: gone if not in a match yet, else they finish the one they are in and are drawn no more."""
        p = self.player(ident)
        if not self._started(p):
            self.players.remove(p)
            return
        if self.format != "groups":
            raise LeagueError({
                "knockout": "The bracket is drawn already. Type 0 for %s and 1 for the other player in the match they miss.",
                "golf": "Everyone's matches are drawn already. Pick Missed for %s in the matches they miss.",
            }.get(self.format, "Everyone's matches are drawn already. Type 0 for %s in the matches they miss.") % p["name"])
        p["out"] = True

    def return_player(self, ident):
        self.player(ident)["out"] = False

    def add_machine(self, name, address="", game=""):
        name = _words(name, 40)
        if not name:
            return None
        if self.state != "setup" and self.format not in ("groups", "knockout"):
            raise LeagueError("The matches are drawn already, so no machine can be added to this format now.")
        if len(self.machines) >= MOST_MACHINES:
            raise LeagueError("A night has %d machines at most." % MOST_MACHINES)
        taken, first, i = {m["name"].casefold() for m in self.machines}, name, 2
        while name.casefold() in taken:
            name, i = "%s (%d)" % (first, i), i + 1
        m = {"id": self._id(), "name": name, "address": address, "game": game, "out": False, "target": 0}
        self.machines.append(m)
        return m

    def add_heard(self, key):
        got = self.heard.pop(key, None)
        if got is None:
            raise LeagueError("That machine is not on the list any more.")
        return self.add_machine(base_game(got["game"]) or got["address"], got["address"], got["game"])

    def remove_machine(self, ident):
        """Take a machine out (it broke down). Its matches without scores go to the other machines; one that was played
        on stays listed, as out."""
        m = self.machine(ident)
        if self.state == "on":
            if self.format in ROUND_ALL:
                raise LeagueError("Everyone needs a score on every machine in this format, so none can be taken out now.")
            rest = [x for x in self.in_use() if x is not m]
            if not rest:
                raise LeagueError("This is the night's only machine. Add another one first.")
            for x in self.matches():
                if x["machine"] == ident and not x["scores"]:
                    self._put_on(x, min(rest, key=lambda r: self._waiting(r["id"]))["id"])
        if any(x["machine"] == ident for x in self.matches()):
            m["out"] = True
        else:
            self.machines.remove(m)

    def return_machine(self, ident):
        self.machine(ident)["out"] = False

    def _waiting(self, machine):
        return sum(1 for x in self.matches() if x["machine"] == machine and not x["scores"])

    def _put_on(self, match, machine):
        """Move a match behind those that wait on *machine*: the game being played there is still its own match's."""
        match["machine"] = machine
        if self.format == "knockout":
            match["id"] = self._id()                        # played in the order of the ids
        else:
            r = next(r for r in self.rounds if any(m is match for m in r))
            r.append(r.pop(next(i for i, m in enumerate(r) if m is match)))

    def move_match(self, ident, machine):
        """Play a match on another machine (its own broke down)."""
        x, m = self.match(ident), self.machine(machine)
        if x["scores"]:
            raise LeagueError("This match has its scores already.")
        if self.format in ROUND_ALL:
            raise LeagueError("Everyone needs a score on every machine in this format, so a match can't be moved.")
        if x["machine"] != m["id"]:
            self._put_on(x, m["id"])

    # ------------------------------------------------------------------------------------------------ the draw
    def games_each(self):
        """How long the night is as it is set up: ``(rounds, matches)``."""
        n, m = len(self.active()), len(self.in_use())
        if n < 2 or not m:
            return 0, 0
        if self.format == "pairs":
            return n - 1 + n % 2, n * (n - 1) // 2
        if self.format in ROUND_ALL:
            return m, m * -(-n // 4)
        if self.format == "knockout":
            return (n - 1).bit_length(), n - 1
        return self.rounds_wanted, self.rounds_wanted * self._group_count(n)

    def _group_count(self, n):
        return max(-(-n // 4), min(len(self.in_use()), n // 2))

    def start(self):
        if self.state != "setup":
            raise LeagueError("The night is on already.")
        if len(self.active()) < 2:
            raise LeagueError("Add at least 2 players first.")
        if not self.in_use():
            raise LeagueError("Add at least 1 machine first.")
        if self.format == "golf" and not all(m["target"] for m in self.in_use()):
            raise LeagueError("Give every machine a target score first.")
        self.state, self.rounds, self.others, self._seen, self._live = "on", [], [], [], {}
        if self.format == "pairs":
            self._draw_pairs()
        elif self.format == "knockout":
            self._draw_seats()
        elif self.format in ROUND_ALL:
            self._draw_best()
        else:
            self._draw_groups()

    def _new_match(self, group, machine, slot=0):
        """*slot*: the match's place in its round of a knockout, from the top. *balls*: pin-golf's, 0 for missed."""
        return {"id": self._id(), "machine": machine, "players": self._play_order(group), "scores": None, "by": "",
                "balls": None, "slot": slot}

    def _new_round(self, groups, machines):
        self.rounds.append([self._new_match(g, m) for g, m in zip(groups, machines)])

    def _play_order(self, group):
        """Who started first the fewest times starts first."""
        first = {p: 0 for p in group}
        for m in self.matches():
            if m["players"][0] in first:
                first[m["players"][0]] += 1
        group = list(group)
        self._rng.shuffle(group)
        return sorted(group, key=first.get)

    def _pick_machines(self, groups):
        """A machine for each group: spread evenly, and the ones its players have played least."""
        ids = [m["id"] for m in self.in_use()]
        self._rng.shuffle(ids)
        played, total = {}, {i: 0 for i in ids}
        for m in self.matches():
            total[m["machine"]] = total.get(m["machine"], 0) + 1
            for p in m["players"]:
                played[p, m["machine"]] = played.get((p, m["machine"]), 0) + 1

        def cost(group, machine):
            return sum((played.get((p, machine), 0) + 1) ** 2 for p in group)
        # the machines that take a part in this draw: each as often as the next, the least used ones first
        slots = [i for _ in range(-(-len(groups) // len(ids))) for i in sorted(ids, key=total.get)][:len(groups)]
        better = True
        while better:
            better = False
            for a in range(len(groups)):
                for b in range(a + 1, len(groups)):
                    now = cost(groups[a], slots[a]) + cost(groups[b], slots[b])
                    if cost(groups[a], slots[b]) + cost(groups[b], slots[a]) < now:
                        slots[a], slots[b], better = slots[b], slots[a], True
        return slots

    def _draw_groups(self):
        """The next round of match play: near each other in the standings, and as few repeat opponents as it can."""
        ids = [p["id"] for p in self.active()]
        self._rng.shuffle(ids)
        if self.rounds:
            place = {row["id"]: row["place"] for row in self.standings()}
            ids.sort(key=lambda i: place[i])
        rank = {p: i for i, p in enumerate(ids)}
        met = {}
        for m in self.matches():
            for a in m["players"]:
                for b in m["players"]:
                    met[a, b] = met.get((a, b), 0) + 1
        groups, at = [], 0
        for size in _sizes(len(ids), self._group_count(len(ids))):
            groups.append(ids[at:at + size])
            at += size

        def cost(group):
            return sum(met.get((a, b), 0) ** 2 * len(ids) * 2 + abs(rank[a] - rank[b])
                       for i, a in enumerate(group) for b in group[i + 1:])
        better = bool(self.rounds)
        while better:                                       # swap two players for as long as that helps
            better = False
            for g in range(len(groups)):
                for h in range(g + 1, len(groups)):
                    for i in range(len(groups[g])):
                        for j in range(len(groups[h])):
                            one, two = list(groups[g]), list(groups[h])
                            one[i], two[j] = two[j], one[i]
                            if cost(one) + cost(two) < cost(groups[g]) + cost(groups[h]):
                                groups[g], groups[h], better = one, two, True
        self._new_round(groups, self._pick_machines(groups))

    def _draw_pairs(self):
        ids = [p["id"] for p in self.active()]
        self._rng.shuffle(ids)
        if len(ids) % 2:
            ids.append(None)                                # whoever meets it sits the round out
        n = len(ids)
        for _ in range(n - 1):
            pairs = [(ids[i], ids[n - 1 - i]) for i in range(n // 2)]
            pairs = [p for p in pairs if None not in p]
            self._new_round(pairs, self._pick_machines(pairs))
            ids = [ids[0], ids[-1]] + ids[1:-1]

    def _draw_best(self):
        ids = [p["id"] for p in self.active()]
        self._rng.shuffle(ids)
        groups, at = [], 0
        for size in _sizes(len(ids), -(-len(ids) // 4)):
            groups.append(ids[at:at + size])
            at += size
        machines = [m["id"] for m in self.in_use()]
        for r in range(len(machines)):
            self._new_round(groups, [machines[(g + r) % len(machines)] for g in range(len(groups))])

    # ---- the knockout
    def _draw_seats(self):
        ids = [p["id"] for p in self.active()]
        self._rng.shuffle(ids)
        size = 2 ** (len(ids) - 1).bit_length()
        ids += [None] * (size - len(ids))
        self.seats = [ids[i] for i in _bracket_order(size)]
        self._draw_known()

    def _levels(self):
        """How many rounds the bracket has."""
        return len(self.seats).bit_length() - 1

    def _slot(self, level, slot):
        """The match in a place of the bracket, or None when it is not drawn (yet)."""
        if level >= len(self.rounds):
            return None
        return next((m for m in self.rounds[level] if m["slot"] == slot), None)

    def _pair(self, level, slot):
        """Who plays in a place of the bracket: None for one not known yet, or for nobody in round 1."""
        if level == 0:
            return self.seats[2 * slot], self.seats[2 * slot + 1]
        return self._through(level - 1, 2 * slot), self._through(level - 1, 2 * slot + 1)

    def _through(self, level, slot):
        """Who goes on from a place of the bracket, or None while that is open."""
        m = self._slot(level, slot)
        if m is not None:
            return m["players"][m["scores"].index(max(m["scores"]))] if m["scores"] else None
        if level == 0:
            a, b = self._pair(0, slot)
            return a if b is None else b if a is None else None
        return None

    def _draw_known(self):
        """Every match whose two players are known; one that a correction gave other players is drawn again."""
        for level in range(self._levels()):
            for slot in range(len(self.seats) >> (level + 1)):
                m, pair = self._slot(level, slot), self._pair(level, slot)
                if m is not None and (m["scores"] or set(m["players"]) == set(pair)):
                    continue
                machine = m["machine"] if m is not None else None
                if m is not None:
                    self.rounds[level].remove(m)
                if None in pair:
                    continue
                if level == len(self.rounds):
                    self.rounds.append([])
                self.rounds[level].append(self._new_match(pair, machine or self._free_machine(pair), slot))
        while self.rounds and not self.rounds[-1]:
            self.rounds.pop()

    def _free_machine(self, pair):
        """The machine with the fewest matches waiting; of those the one these two, then everyone, played least."""
        ids = [m["id"] for m in self.in_use()]
        self._rng.shuffle(ids)
        on = {i: [m for m in self.matches() if m["machine"] == i] for i in ids}
        return min(ids, key=lambda i: (self._waiting(i), sum(len(set(pair) & set(m["players"])) for m in on[i]), len(on[i])))

    def _feeds(self, match):
        """The next match of a knockout match's winner, or None."""
        level = next(i for i, r in enumerate(self.rounds) if any(m is match for m in r))
        return self._slot(level + 1, match["slot"] // 2)

    def _may_become(self, match, scores):
        """LeagueError when a knockout match can't have *scores* (None: none any more)."""
        if self.format != "knockout":
            return
        if scores and scores[0] == scores[1]:
            raise LeagueError("It can't be a tie: one of them has to win.")
        had, nxt = match["scores"], self._feeds(match)
        if had and nxt and nxt["scores"] and (not scores or (had[0] > had[1]) != (scores[0] > scores[1])):
            raise LeagueError("%s's next match is played already. Take its scores out first." % self.player(
                match["players"][had.index(max(had))])["name"])

    def _go_on(self):
        """After a change to the scores: the next round, or the end."""
        if self.state == "setup":
            return
        if self.format == "knockout":
            # a night that was ended early stays over when a score is put right
            if self.state == "on" or any(not m["scores"] for m in self.matches()):
                self._draw_known()
                self.state = "on" if any(not m["scores"] for m in self.matches()) else "done"
            return
        if any(not m["scores"] for m in self.matches()):
            self.state = "on"
        elif self.format == "groups" and len(self.rounds) < self.rounds_wanted and len(self.active()) >= 2:
            self.state = "on"
            self._draw_groups()
        else:
            self.state = "done"

    def finish(self):
        """End the night now: matches without scores are dropped."""
        if self.state != "on":
            return
        if not self.has_scores():
            raise LeagueError("No match has been played yet.")
        self.rounds = [r for r in ([m for m in r if m["scores"]] for r in self.rounds) if r]
        self.rounds_wanted = max(1, len(self.rounds)) if self.format == "groups" else self.rounds_wanted
        self.state, self._live = "done", {}

    def new_night(self):
        """Back to the start with the same players and machines."""
        self.state, self.rounds, self.others, self._seen, self._live = "setup", [], [], [], {}
        self.seats = []
        for row in self.players + self.machines:
            row["out"] = False

    # ------------------------------------------------------------------------------------------------ the scores
    def ready(self, match):
        """None of the match's players is in an earlier match that has no scores yet."""
        for m in self.matches():
            if m is match:
                return True
            if not m["scores"] and set(m["players"]) & set(match["players"]):
                return False
        return True

    def current(self, machine):
        """The match a machine's next game is for: its first one without scores."""
        return next((m for m in self.matches() if m["machine"] == machine and not m["scores"]), None)

    def _machine_of(self, address, game):
        """The night's machine that posted, or None. By address AND game: a card with several games, or two emulators,
        share one address. A machine added by its name takes the address of the first post that fits."""
        title = _plain(base_game(game))
        for m in self.machines:
            if m["address"] == address and _plain(base_game(m["game"])) == title:
                m["game"] = game
                return m
        if not title:
            return None
        typed = [m for m in self.machines if not m["address"] and len(_plain(m["name"])) >= 3
                 and (_plain(m["name"]) in title or title in _plain(m["name"]))]
        if len(typed) > 1:                                  # "Godzilla" and "Godzilla LE": the one said in full
            typed = [m for m in typed if _plain(m["name"]) == title]
        if not typed:                                       # the router gave it another address
            typed = [m for m in self.machines if m["address"] and _plain(base_game(m["game"])) == title
                     and (m["address"], title) not in self._alive]
        if len(typed) != 1:
            return None
        typed[0].update(address=address, game=game)
        return typed[0]

    def take(self, address, doc):
        """One post of a score feed from the machine at *address*. ``(what, match or report)``: ``("filled", match)``,
        ``("aside", report)`` for a game that fits no match, ``("live", None)`` during a game, ``("", None)`` when there
        was nothing to do. The caller saves the night after the first two, and after a machine's address changed."""
        if not isinstance(doc, dict) or doc.get("source") != "PAD score feed":
            return "", None
        game, scores = _words(doc.get("game")), _scores(doc.get("scores"))
        event = doc.get("event")
        if event in ("high_score", "player_score"):         # PAD-2466, PAD-2645: the game is over, its own report counts
            return "", None
        if event is None and scores is None:
            return "", None
        machine = self._machine_of(address, game)
        self._alive.add((address, _plain(base_game(game))))
        if machine is None:
            self._hear(address, game)
        if event is not None:
            if machine is not None:
                self._follow(machine["id"], doc, scores)
            return "live", None
        number, played = _whole(doc.get("game_number"), 2 ** 32), None
        if machine is not None:
            g = self._live.get(machine["id"])
            # a report that was late, or is sent again, leaves the next game alone
            if not (g and g["number"] and number and g["number"] > number and self._clock() - g["at"] <= GAME_SILENT):
                played = self._live.pop(machine["id"], None)
                self._over[machine["id"]] = number
        if self.state != "on":
            return "", None
        # an unanswered report is sent again: the same game twice is one game
        mark = [address, game, number, _whole(doc.get("time"), 2 ** 40), [str(s) for s in scores]]
        if mark in self._seen:
            return "", None
        self._seen = (self._seen + [mark])[-MOST_SEEN:]
        match = self.current(machine["id"]) if machine else None
        balls = self._balls(machine, played, scores) if machine and self.format == "golf" else None
        if machine is None:
            why = NOT_IN_NIGHT
        elif doc.get("game_type") in OTHER_GAMES or doc.get("challenge"):
            why = NOT_STANDARD
        elif match is None:
            why = ALL_PLAYED
        elif not self.ready(match):
            why = STILL_PLAYING
        elif len(scores) != len(match["players"]):
            why = ("It had 1 player, and the match has %d." % len(match["players"]) if len(scores) == 1 else
                   "It had %d players, and the match has %d." % (len(scores), len(match["players"])))
        else:
            scores = self._in_order(match, scores, doc.get("names"))
            balls = balls and self._in_order(match, balls, doc.get("names"))
            if self.format == "knockout" and scores[0] == scores[1]:
                why = TIE
            elif balls and None in balls:
                why = UNSURE % " and ".join(self.player(p)["name"] for p, b in zip(match["players"], balls) if b is None)
            else:
                match.update(scores=scores, balls=balls, by="feed")
                self._go_on()
                return "filled", match
        return "aside", self._set_aside(machine["name"] if machine else base_game(game) or address, scores, why, balls)

    def _in_order(self, match, scores, names):
        """*scores* in the match's play order. The machine says who played (*names*, PAD-2467): the match's own players
        in another order each get their own score. Any other names say nothing about who they are here."""
        if not isinstance(names, list):
            return scores
        said = [_words(n, MOST_NAME).casefold() for n in names]
        ours = [self.player(p)["name"].casefold() for p in match["players"]]
        return [scores[said.index(n)] for n in ours] if sorted(said) == sorted(ours) else scores

    def up(self):
        """``{(address, title): (match id, names in play order)}`` of the matches that can be played now, for each
        machine that has posted."""
        if self.state != "on":
            return {}
        ready, out = self.next_up(), {}
        for m in self.matches():
            machine = self.machine(m["machine"]) if m["id"] in ready else None
            if machine and machine["address"]:
                out[machine["address"], title_of(machine["game"])] = (
                    m["id"], [self.player(p)["name"] for p in m["players"]])
        return out

    def _hear(self, address, game):
        key = "%s %s" % (address, _plain(base_game(game)))
        self.heard.pop(key, None)
        self.heard[key] = {"address": address, "game": game}
        while len(self.heard) > MOST_HEARD:
            del self.heard[next(iter(self.heard))]

    def _follow(self, machine, doc, scores):
        """What happens during a game, for "playing now"."""
        number = _whole(doc.get("game_number"), 2 ** 32)
        if machine in self._over:
            # what is left of a game that ended still comes in, a tilt of its last ball under the next game's number:
            # only a start is the next game (a ball's, where the game did not announce itself)
            if doc["event"] != "game_start" and (doc["event"] != "ball_start" or number == self._over[machine]):
                return
            del self._over[machine]
        g = self._live.get(machine)
        if g is None or g["number"] != number or doc["event"] == "game_start":
            g = self._live[machine] = dict(number=number, players=0, player=0, ball=0, scores=[], at=0, aim={})
        g["at"] = self._clock()
        for key, most in (("players", 8), ("player", 8), ("ball", 99)):
            value = _whole(doc.get(key), most)
            if value is not None:
                g[key] = value
        if scores is not None:
            g["scores"] = scores
            target = self.machine(machine)["target"]
            if self.format == "golf" and target and doc["event"] != "game_start":       # that one may have the old scores
                self._aim(g, target, doc["event"])

    def _aim(self, g, target, event):
        """Pin-golf: on which ball each player reached *target*, from one event of the game. Kept for each player:
        ``ball`` the last one known to be theirs, ``low`` the last ball on which they were still below the target, ``hit`` the
        ball they reached it on, 0 when that can't be told. Events get lost, so a ball counts only when the player was
        seen below the target on that same ball: never a guess."""
        up, ball = g["player"] - 1, g["ball"]
        for i, score in enumerate(g["scores"]):
            a = g["aim"].setdefault(i, {"ball": 0, "low": 1, "hit": None})
            if i == up and ball and event == "ball_start":
                # what is new in the score is the bonus of the ball before; an extra ball can have the same number
                at = a["ball"] or 1
                at = at if ball - at in (0, 1) else 0
            elif i == up and ball and event != "game_end":
                at = ball
            else:
                # not up: the last ball they played, unless the one up is further on than that. The last ball is sure anyway
                at, least = a["ball"], ball if i <= up else ball - 1
                at = at if at >= self.golf_balls or (up >= 0 and ball and at >= least) else 0
            if i == up and ball and event != "game_end":
                if score >= target and a["hit"] is None and event != "ball_start" and a["ball"] and ball != a["ball"]:
                    # the machine counts the ball up before it starts: this can be the bonus of the ball before. The start
                    # tells, and where that one got lost it stays unknown
                    continue
                a["ball"] = ball
            if score < target:
                a["hit"] = None
                if i == up and ball:
                    a["low"] = ball
            elif a["hit"] is None:
                a["hit"] = at if at == a["low"] else 0

    def _balls(self, machine, g, scores):
        """The balls each player of a finished game of pin-golf needed: 0 when they missed, None when it can't be told."""
        out = []
        for i, score in enumerate(scores):
            a = g["aim"].get(i) if g else None
            if score < machine["target"]:
                out.append(0)
            elif a is None:
                out.append(None)
            elif a["hit"] is None:                          # with the last bonus, which only the report has
                out.append(self.golf_balls if a["ball"] == a["low"] >= self.golf_balls else None)
            else:
                out.append(min(a["hit"], self.golf_balls) or None)
        return out

    def next_up(self):
        """The ids of the matches that can be played now: the first of their machine, with nobody in an earlier one."""
        out, busy, taken = set(), set(), set()
        for m in self.matches():
            if m["scores"]:
                continue
            if m["machine"] not in taken and not busy & set(m["players"]):
                out.add(m["id"])
            taken.add(m["machine"])
            busy |= set(m["players"])
        return out

    def live(self, match, next_up):
        """The game being played on the match's machine, when it is this match's as far as can be told, else None.
        During ball 1 a game with fewer players than the match still fits: they may be pressing Start, and some machines
        (Pinball Brothers, Spooky's Unity games) only count a player when that player's first ball starts."""
        g = self._live.get(match["machine"])
        if g is None or match["id"] not in next_up or self._clock() - g["at"] > GAME_SILENT:
            return None
        missing = len(match["players"]) - g["players"]
        if missing < 0 or (missing and g["ball"] > 1):
            return None
        return g

    def _set_aside(self, machine, scores, why, balls=None):
        row = {"id": self._id(), "machine": machine, "scores": scores, "why": why,
               "balls": None if not balls or None in balls else balls}
        self.others = ([row] + self.others)[:MOST_OTHERS]
        return row

    def _put_back(self, match):
        """The scores a match had from a machine are kept with the ones that were not used."""
        if match["scores"] and match["by"] == "feed":
            name = next((m["name"] for m in self.machines if m["id"] == match["machine"]), "")
            self._set_aside(name, match["scores"], "It was taken out of a match.", match["balls"])

    def type_scores(self, ident, scores):
        """Scores typed by hand, in play order; instead of the machine's own when it had sent some. In pin-golf the balls
        each player needed, 0 for missed; the machine's scores stay."""
        match = self.match(ident)
        if self.format == "golf":
            if (not isinstance(scores, list) or len(scores) != len(match["players"])
                    or any(_whole(b, self.golf_balls) is None for b in scores)):
                raise LeagueError("Pick the balls of every player.")
            if scores != match["balls"]:
                match.update(balls=list(scores), scores=match["scores"] or [0] * len(scores), by="hand")
                self._go_on()
            return
        if (not isinstance(scores, list) or len(scores) != len(match["players"])
                or any(_whole(s, MOST_SCORE) is None for s in scores)):
            raise LeagueError("Type a whole number for every player.")
        if scores != match["scores"]:
            self._may_become(match, scores)
            match.update(scores=list(scores), by="hand")
            self._go_on()

    def clear_scores(self, ident):
        """Take a match's scores back, so its next game counts."""
        match = self.match(ident)
        self._may_become(match, None)
        self._put_back(match)
        match.update(scores=None, balls=None, by="")
        self._go_on()

    def use_other(self, other, ident):
        """Use a game that was set aside for a match with as many players."""
        row, match = self._find(self.others, other, "game"), self.match(ident)
        if len(row["scores"]) != len(match["players"]):
            raise LeagueError("The game had %d players and the match has %d." % (len(row["scores"]),
                                                                              len(match["players"])))
        if self.format == "golf":
            if row["machine"] != self.machine(match["machine"])["name"]:
                raise LeagueError("The game was on another machine, which has another target.")
            if not row["balls"]:
                raise LeagueError(NO_BALLS)
        self._may_become(match, row["scores"])
        self.others.remove(row)
        self._put_back(match)
        match.update(scores=row["scores"], balls=row["balls"], by="feed")
        self._go_on()

    def drop_other(self, other):
        self.others.remove(self._find(self.others, other, "game"))

    # ------------------------------------------------------------------------------------------------ the standings
    def match_points(self, match):
        """Each player's points for a match, in play order; None before its scores are in. In pin-golf the balls used,
        one more than the game has for a target that was missed."""
        if not match["scores"]:
            return None
        if self.format == "golf":
            return [b or self.golf_balls + 1 for b in match["balls"]]
        places = _places(match["scores"])
        if self.format == "best":
            everyone = [s for m in self.matches() if m["machine"] == match["machine"] and m["scores"]
                        for s in m["scores"]]
            return [best_points(1 + sum(1 for o in everyone if o > s)) for s in match["scores"]]
        table = (1, 0) if self.format in ("pairs", "knockout") else GROUP_POINTS[len(places)]
        out = []
        for place in places:                                # a tie shares the points of the places it covers
            shared = table[place - 1:place - 1 + places.count(place)]
            out.append(sum(shared) / len(shared))
        return out

    def _wins(self, match):
        """Who won a match on their own; in pin-golf everyone who reached the target."""
        if self.format == "golf":
            return [p for p, balls in zip(match["players"], match["balls"]) if balls]
        if self.format == "best":
            return [p for p, points in zip(match["players"], self.match_points(match)) if points == 100]
        top = max(match["scores"])
        return [p for p, s in zip(match["players"], match["scores"]) if s == top] if match["scores"].count(top) == 1 else []

    def standings(self):
        rows = {p["id"]: dict(id=p["id"], name=p["name"], out=p["out"], points=0, wins=0, played=0)
                for p in self.players}
        for m in self.matches():
            if m["scores"]:
                for p, points in zip(m["players"], self.match_points(m)):
                    rows[p]["points"] += points
                    rows[p]["played"] += 1
                for p in self._wins(m):
                    rows[p]["wins"] += 1
        beaten = {}
        if self.format == "knockout":
            for level, matches in enumerate(self.rounds):
                for m in matches:
                    if m["scores"]:
                        beaten[m["players"][m["scores"].index(min(m["scores"]))]] = level

        def rank(r):
            if self.format == "knockout":                   # who is still in, then the later beaten the better
                return (r["id"] in beaten, -beaten.get(r["id"], 0))
            if self.format == "golf":                       # not everyone has played as many machines during the night
                played = r["played"] or 1
                return (not r["played"], Fraction(r["points"], played), -Fraction(r["wins"], played))
            return (-r["points"], -r["wins"])
        order = sorted(rows.values(), key=lambda r: (rank(r), r["name"].casefold()))
        for i, row in enumerate(order):
            row["place"] = order[i - 1]["place"] if i and rank(order[i - 1]) == rank(row) else i + 1
        return order

    def winners(self):
        return [r["name"] for r in self.standings() if r["place"] == 1 and (r["wins"] or self.format != "golf")
                ] if self.state == "done" else []

    def rounds_won(self):
        """The names with the most points in each finished round, up to the first that is still being played. In a knockout
        those who go on, but nobody for the final: the night's own moment follows it at once. No names when there are
        too many of them."""
        out, order = [], [(r["id"], r["name"]) for r in self.standings()]
        for level, matches in enumerate(self.rounds):
            if any(not m["scores"] for m in matches):
                break
            if self.format == "knockout":
                slots = range(len(self.seats) >> (level + 1))
                on = {self._through(level, s) for s in slots if self._slot(level, s)}
                whole = all(self._through(level, s) for s in slots)     # not one that was ended early
                out.append([name for p, name in order if p in on] if whole and len(slots) > 1 and len(on) <= MOST_WON else [])
                continue
            if self.format == "golf":
                hit = [b for m in matches for b in m["balls"] if b]
                best = {p for m in matches for p, b in zip(m["players"], m["balls"]) if hit and b == min(hit)}
                out.append([name for p, name in order if p in best] if len(best) <= MOST_WON else [])
                continue
            got = {}
            for m in matches:
                for p, points in zip(m["players"], self.match_points(m)):
                    got[p] = got.get(p, 0) + points
            most = max(got.values(), default=0)
            out.append([name for p, name in order if p in got and got[p] == most])
        return out

    # ------------------------------------------------------------------------------------------------ what is shown
    def round_now(self):
        """The number of the round being played: the first with a match to play, else the last."""
        for i, r in enumerate(self.rounds):
            if any(not m["scores"] for m in r):
                return i + 1
        return len(self.rounds)

    def _match_view(self, m, number, next_up):
        names, machines = {p["id"]: p["name"] for p in self.players}, {x["id"]: x["name"] for x in self.machines}
        live = self.live(m, next_up)
        if m["scores"]:
            state = "done"
        elif live:
            state = "playing"
        else:
            state = "up" if m["id"] in next_up else "waiting"
        scores = m["scores"] or (live["scores"] if live else [])
        points = self.match_points(m)
        top = max(m["scores"]) if m["scores"] else None
        out = {"id": m["id"], "round": number, "machine": machines.get(m["machine"], ""), "machine_id": m["machine"],
               "state": state, "by": m["by"], "ball": live["ball"] if live else 0,
               "players": [{"id": p, "name": names.get(p, ""), "score": str(scores[i]) if i < len(scores) else "",
                            "points": _points_text(points[i]) if points else "", "won": top is not None and m["scores"][i] == top,
                            "up": bool(live) and live["player"] == i + 1} for i, p in enumerate(m["players"])]}
        if self.format == "knockout":                       # a win is a win: there is nothing to add up
            for p in out["players"]:
                p["points"] = ""
        if self.format == "golf":
            out["target"] = str(self.machine(m["machine"])["target"])
            fewest = min((b for b in m["balls"] or [] if b), default=None)
            for i, p in enumerate(out["players"]):
                aim = live["aim"].get(i) if live else None
                balls = m["balls"][i] if m["scores"] else min(aim["hit"] or 0, self.golf_balls) if aim else 0
                p.update(points="", balls=balls, missed=bool(m["scores"]) and not balls,
                         won=bool(m["scores"]) and bool(balls) and balls == fewest)
                if m["scores"] and not any(m["scores"]):    # only the balls were typed in
                    p["score"] = ""
        return out

    def _bracket_view(self, rounds):
        """The whole bracket, from the first round to the final: ``players`` from the top, a name is empty while it is not
        known who that is. ``bye``: only one of them, who goes on without a match."""
        names, out = {p["id"]: p["name"] for p in self.players}, []
        views = {m["id"]: m for r in rounds for m in r}
        for level in range(self._levels()):
            out.append([])
            for slot in range(len(self.seats) >> (level + 1)):
                m, pair = self._slot(level, slot), self._pair(level, slot)
                view = views[m["id"]] if m else {"machine": "", "state": "", "players": []}
                told, goes_on = {p["id"]: p["score"] for p in view["players"]}, self._through(level, slot)
                out[-1].append({
                    "machine": view["machine"], "state": view["state"], "bye": not level and None in pair,
                    "players": [{"name": names.get(p, ""), "score": told.get(p, ""), "won": p is not None and p == goes_on,
                                 "lost": None not in (p, goes_on) and p != goes_on} for p in pair]})
        return out

    def view(self):
        """The night as a page draws it. Scores are text: a page's numbers lose the last digits of big ones.

        ``won`` is :meth:`rounds_won` and ``last`` the matches of the last of those rounds: the score that ends a round draws
        the next one too, so ``matches`` never holds it."""
        rounds, won = self._all_rounds(), self.rounds_won()
        return dict(self._view(rounds), won=won, last=rounds[len(won) - 1] if won else [])

    def _all_rounds(self):
        next_up = self.next_up()
        return [[self._match_view(m, i + 1, next_up) for m in r] for i, r in enumerate(self.rounds)]

    def _view(self, rounds):
        now = self.round_now()
        shown = list(rounds[now - 1]) if now else []
        if self.format == "knockout":                       # and what is drawn of the next rounds
            shown += [x for r in rounds[now:] for x in r if x["state"] != "done"]
        # a machine that is through with this round shows what it has next
        for m in self.machines if self.format != "knockout" else ():
            nxt = self.current(m["id"])
            if nxt is not None and all(x["id"] != nxt["id"] for x in shown) and all(
                    x["state"] == "done" for x in shown if x["machine_id"] == m["id"]):
                shown += [x for r in rounds for x in r if x["id"] == nxt["id"]]
        total = (self.rounds_wanted if self.format == "groups" else self._levels() if self.format == "knockout"
                 else len(self.rounds))
        playing = {p for r in self.rounds[now - 1:now] for m in r for p in m["players"]}
        if self.format == "knockout" and now != 1:          # who is out does not sit out
            playing = set(self.seats)
        return {"name": self.name, "format": self.format, "state": self.state, "round": now, "rounds": total,
                "standings": [dict(r, points=_points_text(r["points"])) for r in self.standings()],
                "matches": shown, "winners": self.winners(),
                "bracket": self._bracket_view(rounds) if self.format == "knockout" else [],
                "sits": [p["name"] for p in self.active() if p["id"] not in playing] if self.state == "on" else []}

    def full_view(self):
        """:meth:`view` and what the app's own page needs on top."""
        rounds = self._all_rounds()
        out, each = self._view(rounds), self.games_each()
        out.update(
            players=[dict(p, started=self._started(p)) for p in self.players],
            machines=[dict(m, heard=bool(m["address"]), target=str(m["target"])) for m in self.machines],
            heard=[dict(h, key=k, name=base_game(h["game"]) or h["address"]) for k, h in reversed(self.heard.items())],
            all_rounds=rounds,
            others=[dict(o, scores=[str(s) for s in o["scores"]]) for o in self.others],
            rounds_wanted=self.rounds_wanted, golf_balls=self.golf_balls, length=list(each), has_scores=self.has_scores())
        return out

    # ------------------------------------------------------------------------------------------------ kept in a file
    def keep(self):
        return {"version": 1, "name": self.name, "format": self.format, "rounds_wanted": self.rounds_wanted,
                "state": self.state, "players": self.players, "machines": self.machines, "rounds": self.rounds,
                "others": self.others, "golf_balls": self.golf_balls, "seats": self.seats, "seen": self._seen, "next": self._next}

    @classmethod
    def load(cls, doc, rng=None, clock=time.monotonic):
        """A night from :meth:`keep`'s JSON. ValueError when anything in it is not as this app writes it."""
        def need(ok):
            if not ok:
                raise ValueError("not a league night")

        def text(value, most):
            need(isinstance(value, str) and len(value) <= most)
            return value

        def ident(value):
            need(_whole(value, 2 ** 31))
            return value

        def rows(value, most):
            need(isinstance(value, list) and len(value) <= most and all(isinstance(v, dict) for v in value))
            return value
        need(isinstance(doc, dict) and doc.get("version") == 1)
        n = cls(rng, clock)
        need(doc.get("format") in FORMATS and doc.get("state") in ("setup", "on", "done"))
        n.name, n.format, n.state = text(doc.get("name"), 40), doc["format"], doc["state"]
        need(_whole(doc.get("rounds_wanted"), MOST_ROUNDS))
        n.rounds_wanted = doc["rounds_wanted"]
        # golf_balls, seats, a machine's target and a match's balls and slot came with PAD-2549: a night from before has none
        n.golf_balls = doc.get("golf_balls", 3)
        need(_whole(n.golf_balls, MOST_BALLS))

        def balls(value, count):
            need(value is None or (isinstance(value, list) and len(value) == count
                                   and all(_whole(b, n.golf_balls) is not None for b in value)))
            return value
        n.players = [{"id": ident(p.get("id")), "name": text(p.get("name"), MOST_NAME), "out": p.get("out") is True}
                     for p in rows(doc.get("players"), MOST_PLAYERS)]
        n.machines = [{"id": ident(m.get("id")), "name": text(m.get("name"), 60), "address": text(m.get("address"), 60),
                       "game": text(m.get("game"), 60), "out": m.get("out") is True, "target": m.get("target", 0)}
                      for m in rows(doc.get("machines"), MOST_MACHINES)]
        players, machines = {p["id"] for p in n.players}, {m["id"] for m in n.machines}
        need(len(players) == len(n.players) and len(machines) == len(n.machines))
        need(all(_whole(m["target"], MOST_SCORE) is not None for m in n.machines))
        n.seats = doc.get("seats", [])
        need(isinstance(n.seats, list) and bool(n.seats) == (n.format == "knockout" and n.state != "setup"))
        if n.seats:
            size, sat = len(n.seats), [p for p in n.seats if p is not None]
            need(2 <= size <= MOST_PLAYERS and size & (size - 1) == 0)
            need(all(_whole(p, 2 ** 31) for p in sat) and len(set(sat)) == len(sat) and set(sat) <= players)
            need(all(n.seats[i:i + 2] != [None, None] for i in range(0, size, 2)))
        need(isinstance(doc.get("rounds"), list) and len(doc["rounds"]) <= MOST_PLAYERS)
        for r in doc["rounds"]:
            out = []
            for m in rows(r, MOST_PLAYERS):
                who, scores = m.get("players"), m.get("scores")
                need(isinstance(who, list) and 2 <= len(who) <= 4 and all(_whole(p, 2 ** 31) for p in who))
                need(len(set(who)) == len(who) and set(who) <= players and m.get("machine") in machines)
                need(scores is None or (_scores(scores) is not None and len(scores) == len(who)))
                need(n.format != "golf" or (m.get("balls") is None) == (scores is None))
                need(_whole(m.get("slot", 0), MOST_PLAYERS) is not None)
                out.append({"id": ident(m.get("id")), "machine": m["machine"], "players": who, "scores": scores,
                            "by": m.get("by") if m.get("by") in ("feed", "hand") else "",
                            "balls": balls(m.get("balls"), len(who)), "slot": m.get("slot", 0)})
            need(out)
            n.rounds.append(out)
        for level, r in enumerate(n.rounds if n.seats else []):
            need(level < n._levels() and len({m["slot"] for m in r}) == len(r))
            for m in r:
                need(m["slot"] < len(n.seats) >> (level + 1) and set(m["players"]) == set(n._pair(level, m["slot"])))
                need(not m["scores"] or m["scores"][0] != m["scores"][1])
        need(n.format != "golf" or n.state == "setup" or all(m["target"] for m in n.in_use()))
        need(n.format not in ("pairs", "knockout") or all(len(m["players"]) == 2 for m in n.matches()))
        need(n.state != "on" or n.in_use())
        need((n.state == "setup") == (not n.rounds))
        for o in rows(doc.get("others"), MOST_OTHERS):
            need(_scores(o.get("scores")) is not None)
            n.others.append({"id": ident(o.get("id")), "machine": text(o.get("machine"), 60), "scores": o["scores"],
                             "why": text(o.get("why"), 200), "balls": balls(o.get("balls"), len(o["scores"]))})
        need(isinstance(doc.get("seen"), list))
        n._seen = [s for s in doc["seen"] if isinstance(s, list) and len(s) == 5][-MOST_SEEN:]
        used = [x["id"] for x in n.players + n.machines + n.matches() + n.others]
        need(len(set(used)) == len(used))
        n._next = max(used, default=0) + 1
        if n.seats:
            n._go_on()                                      # nothing to do in a file this app wrote
        return n
