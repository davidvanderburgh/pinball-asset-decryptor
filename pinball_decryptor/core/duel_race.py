"""PAD-2725: the duels (PAD-2600) that the machines' score feeds tell about, each as one race of two.

A machine in a duel says so in every post: its own id, game, name, score, ball and whether it is over, and the same six of
its rival (plugins/stern/score_feed.py ``LIVE_FIELDS``). Either machine's posts are enough; with both, each score is the
higher of the two that were told, as a score only grows. phone_page.py ``ScoreBoard`` owns one of these and holds its
lock around every call."""

import re

#: a race without a winner (a machine left) is shown this long
LEFT_SHOWN = 8.0
#: a race that nothing was heard of for this long, or that was over this long ago, is not shown any more
SILENT = 20 * 60.0
MOST = 4
_ID = re.compile(r"[0-9a-f]{16}")
_NAME = re.compile(r"[A-Z0-9. ]{0,23}")
STATES = ("on", "over", "won", "lost", "tied", "left", "quit")


def _whole(value, most):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most else None


def _side(doc):
    """One of the two as a post tells it, or None."""
    if not isinstance(doc, dict):
        return None
    one, name = doc.get("id"), doc.get("name")
    game, score, ball = _whole(doc.get("game"), 2 ** 32), _whole(doc.get("score"), 2 ** 64), _whole(doc.get("ball"), 255)
    if not (isinstance(one, str) and _ID.fullmatch(one)) or None in (game, score, ball):
        return None
    return dict(key="%s/%d" % (one, game), name=name if isinstance(name, str) and _NAME.fullmatch(name) else "",
                score=score, ball=ball, over=doc.get("over") is True)


class Races:
    def __init__(self, clock):
        self._clock = clock
        self._races = {}                                    # the two keys -> the race

    def take(self, source, event, game, number, doc):
        """What the post *event* of the machine at *source* says: *doc* is its ``duel``, if it has one; *number* counts the
        machine's own games."""
        now = self._clock()
        mine, his = _side(doc), _side(doc.get("rival")) if isinstance(doc, dict) else None
        state = doc.get("state") if mine and his and mine["key"] != his["key"] else None
        pair = frozenset((mine["key"], his["key"])) if state in STATES else None
        for key, race in list(self._races.items()):
            if key == pair or source not in race["machines"]:
                continue
            # this machine plays something else now: a finished race is over for good, another goes on without its card
            # (its start can get lost; what comes late after a game's end already has the next number, so only play counts)
            if pair or event == "game_start" or (event in ("ball_start", "score") and number != race["machines"][source]):
                del race["machines"][source]
                if race["state"] != "on":
                    del self._races[key]
        if not pair:
            return
        race = self._races.get(pair)
        if race is None:
            if state not in ("on", "over"):                 # its end is all that was heard: nothing to draw
                return
            while len(self._races) >= MOST:
                del self._races[min(self._races, key=lambda k: self._races[k]["at"])]
            race = self._races[pair] = dict(game=game, state="on", winner=None, left=None, at=now, ended=None, machines={},
                                            sides=[dict(mine, ticks=[]), dict(his, ticks=[])])
        race["at"] = now
        if source not in race["machines"] and event != "game_end" and race["state"] == "on":
            race["machines"][source] = number
        for told in (mine, his):
            side = self._of(race, told["key"])
            if told["ball"] > side["ball"] > 0:             # a ball ended: what it ended on
                side["ticks"].append(max(side["score"], told["score"]))
            side.update(name=told["name"] or side["name"], score=max(side["score"], told["score"]),
                        ball=max(side["ball"], told["ball"]), over=side["over"] or told["over"])
        if race["state"] != "on":
            return
        a, b = race["sides"]
        if state in ("left", "quit"):
            race.update(state="left", left=race["sides"].index(self._of(race, (his if state == "left" else mine)["key"])))
        elif state in ("won", "lost", "tied") or (a["over"] and b["over"]):
            a["over"] = b["over"] = True
            race.update(state="won", winner=0 if a["score"] > b["score"] else 1)
            if a["score"] == b["score"]:
                race.update(state="tied", winner=None)
        if race["state"] != "on":
            race["ended"] = now

    @staticmethod
    def _of(race, key):
        return next(s for s in race["sides"] if s["key"] == key)

    def view(self):
        """The races to draw, the one heard last first. Scores are text, as in ScoreBoard.view."""
        now = self._clock()
        for key, race in list(self._races.items()):
            if now - race["at"] > SILENT or (race["state"] == "left" and now - race["ended"] > LEFT_SHOWN):
                del self._races[key]
        out = []
        for key, race in sorted(self._races.items(), key=lambda kr: -kr[1]["at"]):
            names = [s["name"] for s in race["sides"]]
            same = names[0] == names[1]                     # two cards of one project: the page numbers them
            out.append(dict(id=" ".join(sorted(key)), game=race["game"], state=race["state"], winner=race["winner"],
                            left=race["left"], machines=list(race["machines"]),
                            sides=[dict(name="" if same else s["name"], score=str(s["score"]), ball=s["ball"], over=s["over"],
                                        ticks=[str(t) for t in s["ticks"]]) for s in race["sides"]]))
        return out
