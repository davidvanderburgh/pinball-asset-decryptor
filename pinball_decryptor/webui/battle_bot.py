"""The Split Flipper Battle's bot (PAD-2738): it plays whole battles in the emulator, both players, and says how full the
health bars were after each round.

It is the Modes tab's bot (modes_bot.py) with other work to do: the same Try it, the same helper process and the same extra
games beside the first one. The matches themselves are played by tools/battlebot_core.py inside that helper, and read off
the battle's own log lines by :mod:`core.battle_bot`. The page reads one key of its own, ``playopts.battle_bot``."""
import json
import subprocess
import sys
import threading

from ..core import battle_bot as BT
from ..core import mode_bot as MB
from ..core import mode_bot_fleet as MF
from ..core import mode_bot_run as MR
from .job_dock import NOT_HERE, dock_of
from .modes_bot import BotMixin, bot_dock
from .modes_bot_pages import SternPage
from .shellx_common import open_dialog

OTHER_BOT = "A bot is playing a mode on the Modes tab. Let it finish or stop it first."
LOST = 3                        # a match that does not reach its end is begun again this often
STEPS = {"menu": "Picking the battle from the start menu...", "pick": "Picking the fighters...",
         "combo": "The combo battle...", "end": "The match is over...", "wait": "Going back to the start menu..."}


class BattleHands(MR.Hands):
    """The helper while it plays battles."""
    step = ("", -1)
    over = None                 # the match that ended last

    def _take(self, d):
        super()._take(d)
        if isinstance(d.get("battle"), str):
            if d["battle"] == "over":
                self.over = d.get("match")
            else:
                self.step = (d["battle"], d.get("match"))

    def begin(self, _shots):
        while not self.ready:
            self.look()
        self._tell_speed()


def play(hands, numbers, job, report, tell, told):
    """One game's share of the matches: each number it takes is played to its end."""
    begun, tour = False, job["opts"]["version"] == "tour"
    while True:
        n = numbers.take()
        if n is None:
            return
        if n == 0:
            hands.look()
            continue
        try:
            for again in range(LOST + 1):
                match = _match(hands, n, job, tour, begun, tell)
                begun = True
                if match.whole():
                    break
                if again == LOST:
                    raise MR.BotError("The battle ended before its last round, %d times." % (LOST + 1))
        except BaseException:
            numbers.back(n)
            raise
        report.add(n, match)
        numbers.done(n)
        told(report)


def _match(hands, n, job, tour, begun, tell):
    match, hands.over, hands.logs, said = BT.Match(tour), None, [], None
    if begun:
        hands.tell("battle go %d" % (n - 1))
    else:
        hands.tell("battle " + json.dumps(dict(BT.wanted(job["opts"], job["cfg"], job["shots"], n))))
    while hands.over is None:
        hands.look()
        for ms, kind, text in hands.logs:
            if kind != "battle":
                continue
            if text.startswith("picked (challenge"):
                match = BT.Match(tour)
            match.feed(ms, text)
        hands.logs = []
        if hands.error:
            raise MR.BotError(hands.error)
        words = STEPS.get(hands.step[0], "")
        if match.on is not None:
            words = "Round %d of %d: %s %d, %s %d" % (match.on["n"], job["rounds"], match.names[0] or "player 1",
                                                      round(match.health[0]), match.names[1] or "player 2", round(match.health[1]))
        if words and words != said:
            said = words
            tell(n, words)
    return match


class BattleExtra(MF.Extra):
    """One more game that plays battles."""
    hands_of = BattleHands

    def _played(self, hands):
        f = self.fleet
        self._check()
        self.playing = True
        f.say("The battle's game %d plays too." % self.number)
        play(hands, f.numbers, f.facts, f.report, lambda _n, _w: None, f.told)


class BattlePage(SternPage):
    """The game the matches are played in is always a new one, with the battle as it is set now."""
    OTHER = "Stopping the game on the emulator: the battle needs a new one with these settings..."
    BUILDS = "Building the battle for the emulator..."

    def _live(self):
        if self.tab._s3_slot() is not None:     # parity: dispatch, a Spike 3 run only has a watch for modes made of blocks
            return {"watch": self.tab._watch_s3}
        return super()._live()

    def has(self, job):
        return self._live() if job["tried"] else None


class BattleBot(BotMixin):
    """``opts``: the Play Options tab, whose key ``battle_bot`` it keeps."""

    def __init__(self, opts):
        self.opts, self.ctx, self.window = opts, opts.ctx, opts.window
        self._bot_popen, self._bot, self._bot_kept = None, None, {}
        self._last = None

    # what the Modes tab's bot finds in its own tab
    @property
    def tab(self):
        return self.window.service("modes")

    def _say(self, text):
        self.tab._say(text)

    def _watch_end(self, proc):
        self.tab._watch_end(proc)

    # ---- the page
    def _there(self):
        """(project, cfg, port text) of the battle that is open, or None."""
        project, cfg = self.opts._battle_cfg()
        return None if not project or cfg is None else (project, cfg)

    def _bot_show(self):
        self.show()

    def show(self, there=None):
        there = there or self._there()
        now = None
        if there is not None:
            project, cfg = there
            job = self._bot if self._bot_busy() else self._bot_kept.get(project)
            now = {"offer": MB.offered(getattr(self.window, "current_mfr", None)), "state": "idle", "matches": BT.MATCHES,
                   "version": "normal", "skills": ["average", "average"], "watch": False, "busy": False, "report": None,
                   "n": 0, "text": "", "games": 1, "note": "", "changed": False}
            if job is not None:
                now.update({k: job[k] for k in ("state", "text", "n", "watch", "note", "report")}, **job["opts"])
                now["busy"] = job is self._bot and self._bot_busy()
                now["games"] = 1 + job["fleet"].playing() if job["fleet"] is not None else 1
                now["changed"] = job["project"] == project and job["cfg"] != cfg
        if now != self._last:
            self._last = now
            self.opts.set(battle_bot=now)
        if self._bot is not None:
            bot_dock(self, self._bot, "battle", "A bot plays the Split Flipper Battle",
                     lambda job=self._bot: self._bot_again(job))

    def _bot_again(self, job):
        """The dock's chip: the window again, on its own page."""
        there = self._there()
        if there is None or there[0] != job["project"] or not dock_of(self).show(self.opts.ns):
            return NOT_HERE
        self.opts.open_sub("battle")
        open_dialog(self.ctx, "battle_bot")
        return ""

    # ---- the buttons
    def why_not(self, there):
        """Why it cannot play now, or ""."""
        from ..plugins.stern import split_battle as SB
        if there is None or not MB.offered(getattr(self.window, "current_mfr", None)):
            return "The bot cannot play this card's game."
        project, cfg = there
        if not cfg["on"]:
            return "Tick Split Flipper Battle on the card first."
        if SB.problems(cfg):
            return "The battle has a problem that has to be put right first. The page says which."
        if self.tab is None or self.tab._bot_busy():
            return OTHER_BOT
        return ""

    def start(self, matches, version, skills, watch):
        if self._bot_busy():
            return False
        there = self._there()
        why = self.why_not(there)
        if there is None:
            return False
        from ..plugins.stern import split_battle as SB
        project, cfg = there
        opts = BT.options(matches, version, skills, bool(cfg.get("tournament")))
        page = BattlePage(self.tab)
        _game, port = self.opts._battle_game(project)
        job = {"project": project, "cfg": cfg, "opts": opts, "plays": opts["matches"], "page": page, "watch": bool(watch),
               "state": "getting", "text": "Getting the battle into the emulator...", "n": 0, "report": None, "rep": None,
               "note": "", "stop": False, "tried": False, "fleet": None, "field": None, "skill": opts["skills"][0],
               "shots": [s for s in SB.port_shots(port) if s], "rounds": int(cfg["n_rounds"]), "slug": "", "program": {},
               "run": None, "aimed": None, "art": None}
        self._bot = job
        self._bot_kept[project] = job
        if why:
            job.update(state="failed", text=why)
            self._bot_show()
            return False
        self._bot_show()
        threading.Thread(target=self._work, args=(job,), daemon=True, name="battle-bot").start()
        return True

    def watch(self, on):
        job = self._bot
        if not self._bot_busy():
            return False
        job.update(watch=bool(on), note="")
        if on and job["state"] == "playing":
            self._bot_front(job)
        self._bot_show()
        return True

    # ---- the worker
    def _bot_extra(self, _job, fleet, recipe, n):
        return BattleExtra(fleet, recipe, n, None)

    def _work(self, job):
        proc = rep = None
        state, text = "failed", ""
        page = job["page"]
        fleet = job["fleet"] = MF.Fleet(job["plays"], [], lambda: job["stop"], self._say)
        try:
            before = self._bot_ui(page.launched)
            threading.Thread(target=self._bot_more, args=(job, fleet, before), daemon=True, name="battle-bot-more").start()
            page.ready(self, job)
            self._bot_say(job, text="Waiting for the game to be ready...")
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            proc = (self._bot_popen or subprocess.Popen)(
                self._bot_ui(page.command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", creationflags=flags)
            stays = not page.ended()
            hands = BattleHands(proc, lambda: job["stop"], lambda: MB.WATCH_SPEED if job["watch"] else MB.SPEED,
                                lambda: stays and page.ended())
            hands.shared = fleet.alive
            hands.begin(None)
            rep = BT.Report(job["opts"])

            def tell(n, words):
                self._bot_say(job, n=n, text=words) if not job["stop"] else None

            def told(r):
                with fleet.lock:
                    self._bot_say(job, report=r.state())
            self._bot_say(job, state="playing", report=rep.state(), rep=rep)
            if job["watch"]:
                self._bot_ui(lambda: self._bot_front(job))
            fleet.begin(job, rep, None, told)
            try:
                play(hands, fleet.numbers, job, rep, tell, told)
            except MR.BotError as e:
                if fleet.alive():
                    self._say("The battle bot's first game is out, the others go on: %s" % e)
                if not fleet.rest():
                    raise
            state = "done"
        except MR.Stopped:
            state = "stopped"
        except (MR.BotError, OSError, subprocess.SubprocessError) as e:
            text = str(e)
        except Exception as e:                                      # noqa: BLE001 - said, not lost with the thread
            text = "The bot stopped: %s: %s" % (type(e).__name__, e)
        fleet.close()
        if proc is not None:
            self._watch_end(proc)                                   # it puts the speed back, then ends
        if job["tried"]:
            self._bot_say(job, text="Stopping the emulator...")
            self.ctx.loop.post(page.give_back)
        self._bot_say(job, state=state, text=text, report=rep.state() if rep is not None and len(rep) else None)
