"""League night (PAD-2340): players, rounds and standings, with the scores taken from the machines' score feeds.

One :class:`Night` holds a night and has no screen, network or maker in it. A *match* is 2 to 4 people playing ONE game
together on one machine, in the order the night draws, so a machine's next finished-game report (docs: the SDK's score
feed, the same from every maker) holds every score of the match in that order. Nobody types a score or logs in.

    groups  Match play: each round everyone plays one game; points by place; the next round is drawn by itself
    pairs   Everyone plays everyone once, two at a time, one point a win
    best    Fixed groups go round all machines; per machine the best score gets 100 points, then 90, 85, 84, 83 ...

The standings are always worked out from the scores, never kept. :meth:`Night.keep` is plain JSON and
:meth:`Night.load` checks every field of it. Not thread-safe: the app calls it on one thread (webui/league_host.py)."""

import random
import re
import time

from .phone_page import GAME_SILENT, _scores, _whole, _words

FORMATS = ("groups", "pairs", "best")
MOST_PLAYERS, MOST_MACHINES, MOST_ROUNDS = 32, 16, 20
MOST_NAME, MOST_OTHERS, MOST_HEARD, MOST_SEEN = 24, 10, 16, 40
MOST_SCORE = 2 ** 64
GROUP_POINTS = {4: (7, 5, 3, 1), 3: (7, 4, 1), 2: (7, 1)}
#: a report of one of these is not each player's own standard game
OTHER_GAMES = ("cooperation", "team", "challenge")

NOT_IN_NIGHT = "This machine is not in the night."
ALL_PLAYED = "No match was waiting on this machine."
STILL_PLAYING = "A player of this machine's next match was still in another match."
NOT_STANDARD = "It was not a standard game, so its scores can't be compared."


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


def _points_text(value):
    return "%d" % value if value == int(value) else "%.1f" % value


class Night:
    def __init__(self, rng=None, clock=time.monotonic):
        self._rng, self._clock = rng or random.Random(), clock
        self.name, self.format, self.rounds_wanted, self.state = "League night", "groups", 4, "setup"
        self.players, self.machines, self.rounds, self.others = [], [], [], []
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
        """Every match, in the order they are to be played."""
        return [m for r in self.rounds for m in r]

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
        return any(p["id"] in m["players"] for m in self.matches())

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
            raise LeagueError("Everyone's matches are drawn already. Type 0 for %s in the matches they miss." % p["name"])
        p["out"] = True

    def return_player(self, ident):
        self.player(ident)["out"] = False

    def add_machine(self, name, address="", game=""):
        name = _words(name, 40)
        if not name:
            return None
        if self.state != "setup" and self.format != "groups":
            raise LeagueError("The matches are drawn already, so no machine can be added to this format now.")
        if len(self.machines) >= MOST_MACHINES:
            raise LeagueError("A night has %d machines at most." % MOST_MACHINES)
        taken, first, i = {m["name"].casefold() for m in self.machines}, name, 2
        while name.casefold() in taken:
            name, i = "%s (%d)" % (first, i), i + 1
        m = {"id": self._id(), "name": name, "address": address, "game": game, "out": False}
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
            if self.format == "best":
                raise LeagueError("Everyone needs a score on every machine in this format, so none can be taken out now.")
            rest = [x for x in self.in_use() if x is not m]
            if not rest:
                raise LeagueError("This is the night's only machine. Add another one first.")
            for x in self.matches():
                if x["machine"] == ident and not x["scores"]:
                    x["machine"] = min(rest, key=lambda r: self._waiting(r["id"]))["id"]
        if any(x["machine"] == ident for x in self.matches()):
            m["out"] = True
        else:
            self.machines.remove(m)

    def return_machine(self, ident):
        self.machine(ident)["out"] = False

    def _waiting(self, machine):
        return sum(1 for x in self.matches() if x["machine"] == machine and not x["scores"])

    def move_match(self, ident, machine):
        """Play a match on another machine (its own broke down)."""
        x, m = self.match(ident), self.machine(machine)
        if x["scores"]:
            raise LeagueError("This match has its scores already.")
        if self.format == "best":
            raise LeagueError("Everyone needs a score on every machine in this format, so a match can't be moved.")
        x["machine"] = m["id"]

    # ------------------------------------------------------------------------------------------------ the draw
    def games_each(self):
        """How long the night is as it is set up: ``(rounds, matches)``."""
        n, m = len(self.active()), len(self.in_use())
        if n < 2 or not m:
            return 0, 0
        if self.format == "pairs":
            return n - 1 + n % 2, n * (n - 1) // 2
        if self.format == "best":
            return m, m * -(-n // 4)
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
        self.state, self.rounds, self.others, self._seen, self._live = "on", [], [], [], {}
        if self.format == "pairs":
            self._draw_pairs()
        elif self.format == "best":
            self._draw_best()
        else:
            self._draw_groups()

    def _new_round(self, groups, machines):
        self.rounds.append([{"id": self._id(), "machine": m, "players": self._play_order(g), "scores": None, "by": ""}
                            for g, m in zip(groups, machines)])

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

    def _go_on(self):
        """After a change to the scores: the next round, or the end."""
        if self.state == "setup":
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
        if event == "high_score":                           # PAD-2466: for the photo, says nothing about a match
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
        if machine is not None:
            self._live.pop(machine["id"], None)
            self._over[machine["id"]] = _whole(doc.get("game_number"), 2 ** 32)
        if self.state != "on":
            return "", None
        # an unanswered report is sent again: the same game twice is one game
        mark = [address, game, _whole(doc.get("game_number"), 2 ** 32), _whole(doc.get("time"), 2 ** 40),
                [str(s) for s in scores]]
        if mark in self._seen:
            return "", None
        self._seen = (self._seen + [mark])[-MOST_SEEN:]
        match = self.current(machine["id"]) if machine else None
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
            match.update(scores=self._in_order(match, scores, doc.get("names")), by="feed")
            self._go_on()
            return "filled", match
        return "aside", self._set_aside(machine["name"] if machine else base_game(game) or address, scores, why)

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
            g = self._live[machine] = dict(number=number, players=0, player=0, ball=0, scores=[], at=0)
        g["at"] = self._clock()
        for key, most in (("players", 8), ("player", 8), ("ball", 99)):
            value = _whole(doc.get(key), most)
            if value is not None:
                g[key] = value
        if scores is not None:
            g["scores"] = scores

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

    def _set_aside(self, machine, scores, why):
        row = {"id": self._id(), "machine": machine, "scores": scores, "why": why}
        self.others = ([row] + self.others)[:MOST_OTHERS]
        return row

    def _put_back(self, match):
        """The scores a match had from a machine are kept with the ones that were not used."""
        if match["scores"] and match["by"] == "feed":
            name = next((m["name"] for m in self.machines if m["id"] == match["machine"]), "")
            self._set_aside(name, match["scores"], "It was taken out of a match.")

    def type_scores(self, ident, scores):
        """Scores typed by hand, in play order; instead of the machine's own when it had sent some."""
        match = self.match(ident)
        if (not isinstance(scores, list) or len(scores) != len(match["players"])
                or any(_whole(s, MOST_SCORE) is None for s in scores)):
            raise LeagueError("Type a whole number for every player.")
        if scores != match["scores"]:
            match.update(scores=list(scores), by="hand")
            self._go_on()

    def clear_scores(self, ident):
        """Take a match's scores back, so its next game counts."""
        match = self.match(ident)
        self._put_back(match)
        match.update(scores=None, by="")
        self._go_on()

    def use_other(self, other, ident):
        """Use a game that was set aside for a match with as many players."""
        row, match = self._find(self.others, other, "game"), self.match(ident)
        if len(row["scores"]) != len(match["players"]):
            raise LeagueError("The game had %d players and the match has %d." % (len(row["scores"]),
                                                                              len(match["players"])))
        self.others.remove(row)
        self._put_back(match)
        match.update(scores=row["scores"], by="feed")
        self._go_on()

    def drop_other(self, other):
        self.others.remove(self._find(self.others, other, "game"))

    # ------------------------------------------------------------------------------------------------ the standings
    def match_points(self, match):
        """Each player's points for a match, in play order; None before its scores are in."""
        if not match["scores"]:
            return None
        places = _places(match["scores"])
        if self.format == "best":
            everyone = [s for m in self.matches() if m["machine"] == match["machine"] and m["scores"]
                        for s in m["scores"]]
            return [best_points(1 + sum(1 for o in everyone if o > s)) for s in match["scores"]]
        table = (1, 0) if self.format == "pairs" else GROUP_POINTS[len(places)]
        out = []
        for place in places:                                # a tie shares the points of the places it covers
            shared = table[place - 1:place - 1 + places.count(place)]
            out.append(sum(shared) / len(shared))
        return out

    def _wins(self, match):
        """Who won a match on their own."""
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
        order = sorted(rows.values(), key=lambda r: (-r["points"], -r["wins"], r["name"].casefold()))
        for i, row in enumerate(order):
            same = i and (order[i - 1]["points"], order[i - 1]["wins"]) == (row["points"], row["wins"])
            row["place"] = order[i - 1]["place"] if same else i + 1
        return order

    def winners(self):
        return [r["name"] for r in self.standings() if r["place"] == 1] if self.state == "done" else []

    def rounds_won(self):
        """The names with the most points in each finished round, up to the first that is still being played."""
        out, order = [], [(r["id"], r["name"]) for r in self.standings()]
        for matches in self.rounds:
            if any(not m["scores"] for m in matches):
                break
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
        return {"id": m["id"], "round": number, "machine": machines.get(m["machine"], ""), "machine_id": m["machine"],
                "state": state, "by": m["by"], "ball": live["ball"] if live else 0,
                "players": [{"id": p, "name": names.get(p, ""), "score": str(scores[i]) if i < len(scores) else "",
                             "points": _points_text(points[i]) if points else "", "won": top is not None and m["scores"][i] == top,
                             "up": bool(live) and live["player"] == i + 1} for i, p in enumerate(m["players"])]}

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
        # a machine that is through with this round shows what it has next
        for m in self.machines:
            nxt = self.current(m["id"])
            if nxt is not None and all(x["id"] != nxt["id"] for x in shown) and all(
                    x["state"] == "done" for x in shown if x["machine_id"] == m["id"]):
                shown += [x for r in rounds for x in r if x["id"] == nxt["id"]]
        total = self.rounds_wanted if self.format == "groups" else len(self.rounds)
        playing = {p for r in self.rounds[now - 1:now] for m in r for p in m["players"]}
        return {"name": self.name, "format": self.format, "state": self.state, "round": now, "rounds": total,
                "standings": [dict(r, points=_points_text(r["points"])) for r in self.standings()],
                "matches": shown, "winners": self.winners(),
                "sits": [p["name"] for p in self.active() if p["id"] not in playing] if self.state == "on" else []}

    def full_view(self):
        """:meth:`view` and what the app's own page needs on top."""
        rounds = self._all_rounds()
        out, each = self._view(rounds), self.games_each()
        out.update(
            players=[dict(p, started=self._started(p)) for p in self.players],
            machines=[dict(m, heard=bool(m["address"])) for m in self.machines],
            heard=[dict(h, key=k, name=base_game(h["game"]) or h["address"]) for k, h in reversed(self.heard.items())],
            all_rounds=rounds,
            others=[dict(o, scores=[str(s) for s in o["scores"]]) for o in self.others],
            rounds_wanted=self.rounds_wanted, length=list(each), has_scores=self.has_scores())
        return out

    # ------------------------------------------------------------------------------------------------ kept in a file
    def keep(self):
        return {"version": 1, "name": self.name, "format": self.format, "rounds_wanted": self.rounds_wanted,
                "state": self.state, "players": self.players, "machines": self.machines, "rounds": self.rounds,
                "others": self.others, "seen": self._seen, "next": self._next}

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
        n.players = [{"id": ident(p.get("id")), "name": text(p.get("name"), MOST_NAME), "out": p.get("out") is True}
                     for p in rows(doc.get("players"), MOST_PLAYERS)]
        n.machines = [{"id": ident(m.get("id")), "name": text(m.get("name"), 60), "address": text(m.get("address"), 60),
                       "game": text(m.get("game"), 60), "out": m.get("out") is True}
                      for m in rows(doc.get("machines"), MOST_MACHINES)]
        players, machines = {p["id"] for p in n.players}, {m["id"] for m in n.machines}
        need(len(players) == len(n.players) and len(machines) == len(n.machines))
        need(isinstance(doc.get("rounds"), list) and len(doc["rounds"]) <= MOST_PLAYERS)
        for r in doc["rounds"]:
            out = []
            for m in rows(r, MOST_PLAYERS):
                who, scores = m.get("players"), m.get("scores")
                need(isinstance(who, list) and 2 <= len(who) <= 4 and all(_whole(p, 2 ** 31) for p in who))
                need(len(set(who)) == len(who) and set(who) <= players and m.get("machine") in machines)
                need(scores is None or (_scores(scores) is not None and len(scores) == len(who)))
                out.append({"id": ident(m.get("id")), "machine": m["machine"], "players": who, "scores": scores,
                            "by": m.get("by") if m.get("by") in ("feed", "hand") else ""})
            need(out)
            n.rounds.append(out)
        need(n.format != "pairs" or all(len(m["players"]) == 2 for m in n.matches()))
        need(n.state != "on" or n.in_use())
        need((n.state == "setup") == (not n.rounds))
        for o in rows(doc.get("others"), MOST_OTHERS):
            need(_scores(o.get("scores")) is not None)
            n.others.append({"id": ident(o.get("id")), "machine": text(o.get("machine"), 60), "scores": o["scores"],
                             "why": text(o.get("why"), 200)})
        need(isinstance(doc.get("seen"), list))
        n._seen = [s for s in doc["seen"] if isinstance(s, list) and len(s) == 5][-MOST_SEEN:]
        used = [x["id"] for x in n.players + n.machines + n.matches() + n.others]
        need(len(set(used)) == len(used))
        n._next = max(used, default=0) + 1
        return n
