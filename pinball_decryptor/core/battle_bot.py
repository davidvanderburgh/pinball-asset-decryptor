"""The bot of the Split Flipper Battle (PAD-2738): what it is asked to play, and what its matches say.

The matches are played on the emulator by tools/battlebot_core.py, which passes on each line the battle writes in the
mode log. :class:`Match` reads one match from those lines and :class:`Report` adds the matches up: how full each health
bar was as each round ended, how often one was empty, what took the health, which abilities fired and who won."""
import re
import threading

from .mode_bot import SKILL, SKILLS

MATCHES, MATCHES_MAX = 20, 200
VERSIONS = ("normal", "tour")
#: the start menu's names for the two versions, and the folder they are in (split_battle.challenge_entries' names)
TITLES, FOLDER = ["SPLIT FLIPPER NORMAL", "SPLIT FLIPPER TOURNAMENT"], "SPLIT FLIPPER"

_N = r"([\d.]+)"
_FULL = re.compile(r"^full health " + _N)
_TOUR = re.compile(r"^tournament round (\d+) - (.+) vs (.+), health " + _N + "$")
_PICK = re.compile(r"^player (\d) picks (.+) \(.*\)$")
_ROUND = re.compile(r"^round (\d+) - (\d+) s, .* lit$")
_LOSES = re.compile(r"^(.+) loses " + _N + r" \((.+)\) - health " + _N + " / " + _N + "$")
_BACK = re.compile(r"^player (\d) gets back " + _N + r" .*- health " + _N + " / " + _N + "$")
_HEALTH = re.compile(r"- health " + _N + " / " + _N)
_FIRES = re.compile(r"^player (\d) fires (.+) \((\w+) (\d+)\)$")
_OVER = re.compile(r"^(round \d+ over|the fight is over|the end \(|round \d+ goes to|round \d+ is a draw)")
_END = re.compile(r"^the end \((.+)\) - health " + _N + " / " + _N + ", (?:player (\\d) wins|.*)$")
_CROWN = re.compile(r"^player (\d) wins the tournament")
_DRAW = re.compile(r"^the tournament is a draw")
#: what the log calls a hit -> what the page calls it, in the page's order
WHYS = (("a lit hit", "Lit shots"), ("a double hit", "Lit shots on double damage"), ("a bonus hit", "2x, 3x and 4x shots"))


def options(matches=MATCHES, version="normal", skills=(SKILL, SKILL), can_tour=True):
    """What was asked for, made whole."""
    try:
        matches = max(1, min(MATCHES_MAX, int(matches)))
    except (TypeError, ValueError):
        matches = MATCHES
    skills = [s if s in SKILLS else SKILL for s in (list(skills or []) + [SKILL, SKILL])[:2]]
    return {"matches": matches, "version": "tour" if version == "tour" and can_tour else "normal", "skills": skills}


def wanted(opts, cfg, shots, number):
    """The helper's ``battle`` command for match *number* (from 1)."""
    both = bool(cfg.get("tournament"))
    return {"tour": opts["version"] == "tour", "titles": TITLES if both else [str(cfg.get("title") or "")],
            "folder": FOLDER if both else "", "first": number - 1, "single": True,
            "skills": [list(SKILLS[s]) for s in opts["skills"]],
            "shots": {name: hex(mask) for name, mask in shots}}


class Match:
    """One match, line by line. ``rounds`` = ``[{"secs", "full", "left": [a, b], "zero": [seconds or None] * 2,
    "fires": [n, n], "names"}]``."""

    def __init__(self, tour=False):
        self.tour, self.rounds, self.names = tour, [], ["", ""]
        self.full, self.health = 0.0, [0.0, 0.0]
        self.on = None                          # the round that is played now
        self.began = self.last = None
        self.winner = None                      # 0, 1, or None for a draw
        self.harm, self.ended = {}, False
        self.crowned = False
        self.fires = {}                         # (player, ability) -> how often

    def _set(self, ms, a, b):
        self.health = [float(a), float(b)]
        r = self.on
        if r is not None:
            for i in (0, 1):
                if self.health[i] <= 0 and r["zero"][i] is None:
                    r["zero"][i] = max(0.0, (ms - r["at"]) / 1000.0)

    def feed(self, ms, text):
        """A line of the battle; True once the match has its ending."""
        if self.began is None:
            self.began = ms
        self.last = ms
        m = _PICK.match(text)
        if m and not self.rounds:
            i = int(m[1]) - 1
            self.names[i] = self.names[i] or m[2]
        m = _FULL.match(text)
        if m:
            self.full = float(m[1])
            self.health = [self.full, self.full]
        m = _TOUR.match(text)
        if m:
            self.full, self.names = float(m[4]), [m[2], m[3]]
            self.health = [self.full, self.full]
            self.on = None
        m = _ROUND.match(text)
        if m:
            self.on = {"at": ms, "secs": int(m[2]), "full": self.full, "left": None, "zero": [None, None],
                       "fires": [0, 0], "names": list(self.names), "n": int(m[1])}
            self.rounds.append(self.on)
        m = _FIRES.match(text)
        if m:
            key = (int(m[1]) - 1, m[2], m[3])
            self.fires[key] = self.fires.get(key, 0) + 1
            if self.on is not None:
                self.on["fires"][key[0]] += 1
        m = _LOSES.match(text)
        if m:
            self.harm[m[3]] = self.harm.get(m[3], 0.0) + float(m[2])
        m = _LOSES.match(text) or _HEALTH.search(text)
        if m:
            self._set(ms, m[m.lastindex - 1], m[m.lastindex])
        if _OVER.match(text) and self.on is not None:
            self.on["left"], self.on = list(self.health), None
        m = _END.match(text)
        if m:
            self.ended = m[1] != "the ball drained for good"       # cut short: rounds are left to play
            if not self.crowned:
                self.winner = int(m[4]) - 1 if m[4] else None
        m = _CROWN.match(text)
        if m:
            self.winner, self.crowned = int(m[1]) - 1, True
        if _DRAW.match(text):
            self.winner, self.crowned = None, True
        return self.ended

    def whole(self):
        return self.ended and bool(self.rounds) and all(r["left"] is not None for r in self.rounds)


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def _pct(left, full):
    return 100.0 * left / full if full else 0.0


class Report:
    """The matches of one run, from all its games. ``left`` is always a share (0-100) of the full bar."""

    def __init__(self, opts, names=((), ())):
        self.opts, self.names = opts, names
        self.lock = threading.Lock()
        self.matches = []

    def add(self, number, match):
        with self.lock:
            self.matches.append((number, match))

    def __len__(self):
        return len(self.matches)

    def state(self):
        """What the page shows."""
        with self.lock:
            got = list(self.matches)
        ms = [m for _n, m in got]
        out = {"matches": len(ms), "wanted": self.opts["matches"], "tour": self.opts["version"] == "tour",
               "skills": self.opts["skills"], "rounds": [], "wins": [0, 0], "draws": 0, "fires": [], "harm": [],
               "secs": _mean((m.last - m.began) / 1000.0 for m in ms), "fighters": [], "rows": []}
        for m in ms:
            if m.winner is None:
                out["draws"] += 1
            else:
                out["wins"][m.winner] += 1
        for k in range(max([len(m.rounds) for m in ms] or [0])):
            rs = [m.rounds[k] for m in ms if len(m.rounds) > k]
            zeros = [z for r in rs for z in r["zero"] if z is not None]
            out["rounds"].append({
                "n": k + 1, "played": len(rs), "full": rs[0]["full"], "secs": rs[0]["secs"],
                "left": [_mean(_pct(r["left"][i], r["full"]) for r in rs) for i in (0, 1)],
                "points": [_mean(r["left"][i] for r in rs) for i in (0, 1)],
                "low": _mean(min(_pct(x, r["full"]) for x in r["left"]) for r in rs),
                "high": _mean(max(_pct(x, r["full"]) for x in r["left"]) for r in rs),
                "zero": sum(1 for r in rs if any(z is not None for z in r["zero"])),
                "zero_at": _mean(zeros), "fires": [_mean(r["fires"][i] for r in rs) for i in (0, 1)]})
        harm = {}
        for m in ms:
            for why, n in m.harm.items():
                harm[why] = harm.get(why, 0.0) + n
        total, known = sum(harm.values()), dict(WHYS)
        order = [w for w, _t in WHYS]
        for why in sorted(harm, key=lambda w: (order.index(w) if w in order else 99, -harm[w])):
            out["harm"].append({"why": known.get(why, why[:1].upper() + why[1:]), "share": 100.0 * harm[why] / total if total else 0.0,
                                "each": harm[why] / len(ms)})
        fires = {}
        for m in ms:
            for (who, name, kind), n in m.fires.items():
                fires[(who, name)] = fires.get((who, name), 0) + n
        for (who, name), n in sorted(fires.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1])):
            out["fires"].append({"who": who, "name": name, "n": n})
        tally = {}
        for m in ms:
            for i in (0, 1):
                for r in (m.rounds if out["tour"] else m.rounds[:1]):
                    t = tally.setdefault((i, r["names"][i]), [0, 0])
                    t[0] += 1
                    if out["tour"]:
                        t[1] += r["left"][i] > r["left"][1 - i]
                    else:
                        t[1] += m.winner == i
        for (who, name), (n, won) in sorted(tally.items()):
            out["fighters"].append({"who": who, "name": name, "n": n, "won": won})
        for number, m in got:
            out["rows"].append({
                "n": number, "names": [list(r["names"]) for r in (m.rounds if out["tour"] else m.rounds[:1])],
                "winner": m.winner, "secs": (m.last - m.began) / 1000.0,
                "left": [[round(_pct(x, r["full"])) for x in r["left"]] for r in m.rounds]})
        out["rows"].sort(key=lambda r: r["n"])
        return out
