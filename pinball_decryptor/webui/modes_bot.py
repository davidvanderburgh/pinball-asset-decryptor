"""The Modes tab's bot (PAD-2554): it plays the open Blocks mode in the emulator many times and says how that went.

The page reads one key, ``bot``: what the bot is doing or found for the open mode (:meth:`BotMixin._bot_show`), and
whether it is offered here at all. One worker thread gets the mode into the emulator (a run of Try it that has it as it
is saved, else a new one) and plays it (:mod:`core.mode_bot_run`) with the emulator's helper. What differs from page to page
is in :mod:`webui.modes_bot_pages`.

Where the computer has room, more hidden games join the first one and share its plays (PAD-2664, core/mode_bot_fleet.py):
:meth:`BotMixin._bot_more` starts them from the commands the first one was started with."""
import copy
import os
import subprocess
import sys
import threading
import time

from ..core import mode_bot as MB
from ..core import mode_bot_fleet as MF
from ..core import mode_bot_run as MR
from ..core import rigslot
from ..core import shot_ways as SW
from . import emu_windows
from .job_dock import NOT_HERE, dock_of
from .modes_bot_pages import log_title, page_of        # noqa: F401  (log_title: the tests')
from .shellx_common import open_dialog
from .tabs.base import rpc

NO_FIELD = "The playfield window is closed. It opens again the next time the game starts."
WATCH_WAIT_S = 60


def bot_dock(tab, job, key, title, reopen):
    """Tell the dock how far *tab*'s bot is with *job* (the battle's bot too)."""
    dock, state, rep = dock_of(tab), job["state"], job["report"] or {}
    if tab._bot_busy():
        bal, run = job.get("balance"), job.get("run")
        if bal is None:
            part = rep.get("matches", rep.get("plays", 0)) / max(1, job["plays"])
        else:                                               # a round: half of it looks for values, half plays them
            part = ((run["report"] or {}).get("plays", 0) / max(1, run["plays"]) + 1 if run else bal["part"]) / 2
            part = (bal["round"] - 1 + part) / bal["rounds"] if bal["round"] else 0
        dock.run(key, title, "robot", pct=100 * part, text=(run or job)["text"], reopen=reopen)
    elif state in ("done", "failed"):
        dock.end(key, failed=state == "failed")
    else:
        dock.gone(key)


class BotMixin:
    def _init_bot(self):
        #: a test's stand-in for subprocess.Popen
        self._bot_popen = None
        self._bot = None                        # the job: slug, name, state, text, n, plays, skill, report...
        self._bot_kept = {}                     # (project, slug) -> the last job, for as long as the app is open
        self._bot_fast = False                  # Try it is pressed by the bot: its game may run faster than real time
        self.set(bot=None)

    # ---- the page -----------------------------------------------------------------------
    def _watch_opened(self, slug, program):
        super()._watch_opened(slug, program)
        self._bot_show()

    def _watch_show(self):
        super()._watch_show()                           # each look at a page, and each change of a run, passes here
        self._bot_show()

    def _watch_follow(self):
        super()._watch_follow()
        self._bot_show()                                # another mode, card or maker may be there by now

    def _bot_busy(self):
        return self._bot is not None and self._bot["state"] in ("getting", "playing", "stopping", "balancing")

    def _bot_elsewhere(self):
        """The Split Flipper Battle's bot has the emulator (PAD-2738)."""
        options = getattr(self.window, "service", lambda _n: None)("playopts")
        other = getattr(options, "bot", None)
        return other is not None and other._bot_busy()

    def _bot_shown(self, there):
        """The job the page shows: the one that runs, whichever mode it plays, else the open mode's last one."""
        if there is None:
            return None
        return self._bot if self._bot_busy() else self._bot_kept.get((there[2], there[0]))

    def _bot_show(self):
        """The page's ``bot``: :meth:`_bot_shown` and what the open mode is."""
        page = page_of(self)
        there = page.open()
        if there is None:
            now = None
        else:
            slug, program, _project = there
            job = self._bot_shown(there)
            now = {"offer": page.offered(), "open": slug, "state": "idle",
                   "several": sys.platform == "win32" and (os.cpu_count() or 1) >= MF.SMALL
                   and MF.offered(getattr(self.window, "current_mfr", None)), "taken": self._bot_elsewhere()}
            if job is not None:
                now.update({k: job[k] for k in ("slug", "name", "state", "text", "n", "plays", "skill", "report", "watch",
                                                 "note")})
                now["games"] = 1 + job["fleet"].playing() if job["fleet"] is not None else 1
                now["drawn"] = self._bot_rolls(job) or bool(job["rep"] is not None and job["aimed"])
                now["busy"] = job is self._bot and self._bot_busy()
                now["changed"] = job["slug"] == slug and job["program"] != program
                now["balance"] = self._balance_state(job)
        if now != self.get("bot"):
            self.set(bot=now)
        if self._bot is not None:
            bot_dock(self, self._bot, "bot:" + self._bot["slug"], "A bot plays %s" % self._bot["name"],
                     lambda job=self._bot: self._bot_again(job))

    def _bot_again(self, job):
        """The dock's chip: the window again, with the mode it is about."""
        if not dock_of(self).show(self.ns):
            return NOT_HERE
        there = page_of(self).open()
        if there is None or there[0] != job["slug"]:
            self.select(job["slug"])
            there = page_of(self).open()
        if there is None or (there[2], there[0]) != (job["project"], job["slug"]):
            return NOT_HERE
        open_dialog(self.ctx, "mode_bot")
        return ""

    @staticmethod
    def _bot_rolls(job):
        """Does the job's helper say how the ball rolled? One that sends its game's picture (``art``) does not."""
        return job["field"] is not None and "art" not in job["field"]

    @staticmethod
    def _bot_aimed(job):
        """The field the games of a helper without paths are drawn on (core/shot_ways.py), or None: PAD does not know where
        any shot the mode is about is, and the report stays words."""
        shots = [s for line in MB.needed_shots(job["program"]) for s in line["shots"]] or list(job["shots"])
        try:
            field = job["page"].aimed(job)
            return field if field and SW.drawn(field, shots) else None
        except Exception:                                       # noqa: BLE001 - only a picture: the bot plays without it
            return None

    def _bot_say(self, job, **kw):
        def put():
            job.update(kw)
            self._bot_show()
        self.ctx.loop.post(put)

    # ---- the buttons --------------------------------------------------------------------
    @rpc
    def bot_start(self, plays=MB.PLAYS, skill=MB.SKILL, watch=False):
        """Let a bot play it: the open mode, ``plays`` times, by a player as good as ``skill``; ``watch`` = somebody
        looks on (:meth:`bot_watch`)."""
        if self._bot_busy() or self._bot_elsewhere():
            return False
        self._save_if_edited()
        page = page_of(self)
        there = page.open()
        if there is None or not page.offered():
            return False
        slug, program, project = there
        try:
            plays = max(1, min(MB.PLAYS_MAX, int(plays)))
        except (TypeError, ValueError):
            plays = MB.PLAYS
        job = self._bot_job(page, slug, program, project, plays, skill, watch)
        self._bot_begin(job, self._bot_work)
        return True

    def _bot_job(self, page, slug, program, project, plays, skill, watch):
        """What the bot is asked to do, and what comes of it."""
        shots = page.shots()
        for line in MB.needed_shots(program):
            if isinstance(shots, dict):
                shots.update({n: None for n in line["shots"] if n not in shots})
            else:
                shots += [n for n in line["shots"] if n not in shots]
        return {"slug": slug, "name": program.get("name") or page.name(slug) or slug.upper(), "program": copy.deepcopy(program),
               "state": "getting", "text": "Getting the mode into the emulator...", "n": 0, "plays": plays,
               "skill": skill if skill in MB.SKILLS else MB.SKILL, "report": None, "shots": shots,
               "project": project, "page": page, "watch": bool(watch), "note": "", "stop": False, "tried": False,
               "rep": None, "fleet": None, "field": None, "art": None, "profile": page.profile(), "aimed": None,
               "run": None, "balance": None, "had": []}

    def _bot_begin(self, job, work):
        job["aimed"] = self._bot_aimed(job)
        self._bot = job
        self._bot_kept[(job["project"], job["slug"])] = job
        self._bot_show()
        threading.Thread(target=work, args=(job,), daemon=True, name="mode-bot").start()

    @rpc
    def bot_watch(self, on=True):
        """Watch it play: the game at normal speed, with its window and the playfield's in front. Off: fast again."""
        job = self._bot
        if not self._bot_busy():
            return False
        for at in (job, job["run"]):                    # PAD-2665: the run is the set of values that is being played
            if at is not None:
                at.update(watch=bool(on), note="")
                if on and at["state"] == "playing":
                    self._bot_front(at)
        self._bot_show()
        return True

    @rpc
    def bot_field(self):
        """The playfield picture the shown job's games are drawn on: ``{"art", "w", "h", "at"}``, in the pixels their paths
        are measured in, or None when there is no picture of that shape."""
        job = self._bot_shown(page_of(self).open())
        if not job:
            return None
        if not self._bot_rolls(job):
            return self._bot_aimed_field(job)
        field = job["field"]
        if job["art"] is None:
            job["art"] = job["page"].picture(job) or {}
        art, (w, h) = job["art"], field["size"]
        if not art.get("art") or not art.get("h") or abs((art["w"] / art["h"]) / (w / h) - 1) > 0.03:
            return None
        return {"art": art["art"], "w": w, "h": h, "at": field["at"]}

    @rpc
    def bot_game(self, n):
        """One of the shown job's plays with every shot of it (:meth:`core.mode_bot.Report.game`), or None."""
        job = self._bot_shown(page_of(self).open())
        got = job["rep"].game(n) if job and job["rep"] is not None else None
        return got if got is None or not job["aimed"] or self._bot_rolls(job) else SW.steps(self._bot_laid(job), got)

    def _bot_laid(self, job):
        """The job's aimed field on the picture there is: the helper's own, the app's, or none (``art`` "")."""
        if job["art"] is None:
            field = job["aimed"]
            laid = SW.on_picture(field, job["field"])
            if laid is None:
                pic = job["page"].picture(job) or {}
                fits = pic.get("art") and pic.get("h") and abs((pic["w"] / pic["h"]) / (field["w"] / field["h"]) - 1) <= 0.03
                laid = dict(field, art=pic["art"] if fits else "")
            job["art"] = laid
        return job["art"]

    def _bot_aimed_field(self, job):
        """:meth:`bot_field` for a helper without paths: ``aimed`` tells the page to say so, ``marks`` are all the places the
        shots have, for a playfield drawn as an outline."""
        if not job["aimed"]:
            return None
        laid = self._bot_laid(job)
        shots = sorted({s for i in laid["inserts"] for s in i["shots"]} | set(laid.get("ways") or ()))
        at = {s: p for s, p in ((s, SW.place(laid, s)) for s in shots) if p}
        return {"art": laid["art"], "w": laid["w"], "h": laid["h"], "at": at, "aimed": True,
                "marks": [] if laid["art"] else sorted(at.values())}

    def _bot_front(self, job):
        there = emu_windows.to_front()
        job["note"] = NO_FIELD if there and not there["field"] and not rigslot.hidden() else ""

    @rpc
    def bot_stop(self):
        """Stop: what has been played so far is reported."""
        job = self._bot
        if not self._bot_busy() or job["stop"]:
            return
        for at in (job, job["run"]):
            if at is not None:
                at["stop"] = True
                if at["tried"] and at["state"] == "getting":
                    at["page"].cancel()
        job.update(state="stopping", text="Stopping...")
        self._bot_show()

    def _bot_close(self):
        """The app closes: the helper goes with it, and so do the extra games."""
        for job in (self._bot, self._bot and self._bot["run"]):
            if job is not None:
                job["stop"] = True
                if job["fleet"] is not None:
                    job["fleet"].close()

    # ---- the worker ---------------------------------------------------------------------
    def _bot_ui(self, fn, wait=60):
        """``fn()`` on the UI loop, from the worker."""
        box, done = [], threading.Event()

        def run():
            try:
                box.append((True, fn()))
            except Exception as e:                      # noqa: BLE001 - handed back
                box.append((False, e))
            done.set()
        self.ctx.loop.post(run)
        if not done.wait(wait):
            raise MR.BotError("The app did not answer.")
        if not box[0][0]:
            raise box[0][1]
        return box[0][1]

    def _bot_words(self, job, words):
        """On the UI loop: what the job is at."""
        if job["text"] != words and not job["stop"]:
            job["text"] = words
            self._bot_show()

    def _bot_wait(self, job, what, seconds, why, look=0.5):
        """Until ``what()``, asked on the UI loop, is something."""
        end = time.monotonic() + seconds
        while True:
            if job["stop"]:
                raise MR.Stopped()
            got = self._bot_ui(what)
            if got:
                return got
            if time.monotonic() > end:
                raise MR.BotError(why)
            time.sleep(look)

    def _bot_live(self, slug):
        """The mode's own numbers, read from the worker while the UI loop writes them."""
        watch = self._watch
        for _i in range(5):
            try:
                return copy.deepcopy(watch.live.get(slug)) if watch is not None else None
            except RuntimeError:                        # it grew just then
                time.sleep(0.01)
        return None

    def _bot_told(self, job, rep):
        """A play is over, in any of the games: told in the order they ended."""
        with job["fleet"].lock:
            self._bot_say(job, report=rep.state())

    def _bot_extra(self, job, fleet, recipe, n):
        return MF.Extra(fleet, recipe, n, job["skill"])

    def _bot_more(self, job, fleet, before):
        """More games beside the first one, as soon as it is known how that was started. In a thread of its own.
        ``before``: the launch the page had seen before this one."""
        page, over = job["page"], lambda: job["stop"] or fleet.over.is_set() or fleet.numbers.all_out()
        if job["plays"] < 2 or sys.platform != "win32":
            return      # a Mac's container holds one game, and a Linux desktop gives no root to set up a second rig
        try:
            idle, recipe = MF.idle_cores(), None
            while recipe is None:
                if over():
                    return
                recipe = self._bot_ui(lambda: page.more(job, before))
                if recipe is None:
                    time.sleep(0.3)
            if not recipe:
                return
            flags = {"creationflags": subprocess.CREATE_NO_WINDOW}
            got = subprocess.run(recipe.room, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=60, **flags)
            cores, free = MF.room_of(got.stdout.decode("utf-8", "replace"))
            games = MF.games_for(recipe.cost, cores, free, job["plays"], rigslot.running(recipe.but), idle)
            forced = os.environ.get("PAD_BOT_GAMES", "")            # for timing one number of games against another
            games = int(forced) if forced.isdigit() else games
            if games > 1:
                self._say("The bot plays on %d games at once." % games)
            for n in range(2, games + 1):
                if over() or not fleet.add(self._bot_extra(job, fleet, recipe, n)):
                    return
        except Exception as e:                                      # noqa: BLE001 - the first game plays on by itself
            self._say("The bot plays on one game: %s" % e)

    def _bot_work(self, job):
        state, text, rep = self._bot_play(job)
        self._bot_say(job, state=state, text=text, report=rep.state() if rep and rep.plays else None)

    def _bot_play(self, job, enough=lambda _state, _rep: False):
        """The job's plays: (its state, why, its report). A game that sticks or quits by itself part way (Guns N' Roses
        does at times: exit code 255) is started once more, and the plays it had count. Not when somebody watches it,
        who can close its window, nor when the plays are ``enough(state, report)``."""
        state, why, rep = self._bot_session(job)
        if state != "failed" or rep is None or not job["tried"] or job["stop"] or job["watch"] or enough(state, rep):
            return state, why, rep
        self._say("The bot: %s The game is started once more." % why)
        job.update(had=rep.plays, tried=False, state="getting", text="Starting the game once more...")
        state, why, again = self._bot_session(job)
        return state, why, rep if again is None else again

    def _bot_session(self, job):
        """Gets the job's program into the emulator, plays it and puts everything back: (its state, why, its report)."""
        proc = rep = None
        state, text = "failed", ""
        page, program = job["page"], job["program"]
        fleet = job["fleet"] = MF.Fleet(job["plays"], job["shots"], lambda: job["stop"], self._say,
                                        {p.n for p in job["had"]})
        try:
            before = self._bot_ui(page.launched)
            threading.Thread(target=self._bot_more, args=(job, fleet, before), daemon=True, name="mode-bot-more").start()
            page.ready(self, job)
            if not job["tried"]:
                self._bot_ui(lambda: self._watch_ask("resume"))     # a game paused from the page never gets ready
            self._bot_say(job, text="Waiting for the game to be ready...")
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            proc = (self._bot_popen or subprocess.Popen)(
                self._bot_ui(page.command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=flags)
            stays = not page.ended()
            hands = MR.Hands(proc, lambda: job["stop"], lambda: MB.WATCH_SPEED if job["watch"] else MB.SPEED,
                             lambda: stays and page.ended())
            hands.shared = fleet.alive
            hands.begin(job["shots"])
            slug, there, title, others = self._bot_ui(lambda: page.facts(job))
            self._bot_wait(job, lambda: self._bot_live(slug) is not None, WATCH_WAIT_S,
                           "The game does not say what the mode is doing.", 0.2)
            from ..plugins.stern.blocks_sim import Sim
            rep = MB.Report(program, hands.can, job["skill"], job["plays"])
            rep.plays = list(job["had"])
            brain = MB.Brain(program, Sim(program), hands.can, job["skill"], seed=time.time_ns())

            def tell(n, words):
                self._bot_say(job, n=n, text=words) if not job["stop"] else None

            self._bot_say(job, state="playing", report=rep.state(), rep=rep, field=hands.field)
            if job["watch"]:
                self._bot_ui(lambda: self._bot_front(job))
            names, told = (there["vars"], there["timers"]), lambda r: self._bot_told(job, r)
            fleet.begin((slug, names, title, others, self._bot_ui(lambda: self._watch.modes)), rep, program, told)
            try:
                MR.Player(hands, brain, rep, lambda: self._bot_live(slug), slug, title, names, tell, told,
                          others=others).run(fleet.numbers)
            except MR.BotError as e:
                if fleet.alive():
                    self._say("The bot's first game is out, the others go on: %s" % e)
                if not fleet.rest():
                    raise
            state, text = "done", ""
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
        return state, text, rep
