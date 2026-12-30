"""The Modes tab's Balance (PAD-2665): the bot looks for other values of the open mode's own numbers, until a player
finishes it as often as asked, and offers them.

:mod:`core.mode_balance` finds what to try on the desk; each set it picks is then played in the game itself, by the same
sessions as Let a bot play it (:meth:`modes_bot.BotMixin._bot_session`). A set that is tried is a *trial*: Try it builds it
in place of the saved mode (:meth:`BalanceMixin._trial_modes`, :meth:`BalanceMixin._trial_folder`), and the mode's own
files are only read. What is accepted goes back to the page as a program (:meth:`BalanceMixin.bot_accept`), which puts it
in as one edit of the user's."""
import contextlib
import copy
import os
import shutil
import tempfile

from ..core import mode_balance as BAL
from ..core import mode_bot as MB
from .modes_bot_pages import clock_into, page_of, with_clock
from .tabs.base import rpc

TRIAL_UNBUILT = "The mode with the new values did not build, so they were not tried."
TRIAL_MARK = "trial"            # a file beside the Try it stage: what is in the stage may be a trial's


class BalanceMixin:
    def _init_balance(self):
        self._trial = None                      # (what the mode belongs to, its slug or file, the program to play)
        self._clock_put = {}                    # (page, title, file) -> the seconds the page's program last had

    # ---- a trial in place of the saved mode ---------------------------------------------
    def _trial_modes(self, where):
        """``{slug or file: program}`` that Try it builds instead of what is saved, or None."""
        trial = self._trial
        if trial is None or trial[0] != where:
            return None
        if not isinstance(where, tuple):        # parity: only Spike 2's stage is used again by the next Try it
            os.makedirs(self._tryit_base, exist_ok=True)
            with open(os.path.join(self._tryit_base, TRIAL_MARK), "w", encoding="utf-8"):
                pass
        return {trial[1]: copy.deepcopy(trial[2])}

    def _trial_unbuilt(self, where, built):
        """Is there a trial that is not among what was ``built``? The saved mode must not be played in its place."""
        trial = self._trial
        return trial is not None and trial[0] == where and trial[1] not in (built or ())

    @property
    def _trial_was(self):
        """The modes built last may be a trial's."""
        return os.path.isfile(os.path.join(self._tryit_base, TRIAL_MARK))

    def _trial_built(self, where):
        """The stage is built: with no trial, it has the saved modes again."""
        if (self._trial is None or self._trial[0] != where) and self._trial_was:
            os.remove(os.path.join(self._tryit_base, TRIAL_MARK))

    @contextlib.contextmanager
    def _trial_folder(self, page, label, modes):
        """The ``folder`` a maker's Try it takes its modes from: ``{}`` = the title's own, or a copy of it with the trial.
        ``modes``: the maker's custom_modes module."""
        trial = self._trial
        if trial is None or trial[0] != (page, label):
            yield {}
            return
        base = tempfile.mkdtemp(prefix="pad-balance-")
        try:
            own, saved = modes.title_dir(label), modes.blocks_path(label, trial[1])
            folder = os.path.join(base, os.path.basename(own))
            shutil.copytree(own, folder)
            modes.blocks_module().save(os.path.join(folder, os.path.relpath(saved, own)), trial[2])
            clock_into(os.path.join(folder, trial[1]), trial[2]["seconds"])
            yield {"folder": folder}
        finally:
            shutil.rmtree(base, ignore_errors=True)

    # ---- a maker's clock, which is in the mode's form -----------------------------------
    def _run_clocks(self, page, label, modes):
        """``{file: seconds}`` a maker's run starts with: the form's, and the trial's of the mode that is tried."""
        out = {fn: with_clock({}, modes.read_mode(label, fn))["seconds"] for fn in modes.mode_files(label)}
        if self._trial is not None and self._trial[0] == (page, label):
            out[self._trial[1]] = self._trial[2]["seconds"]
        return out

    def _blocks_clock(self, page, label, modes, fn, program):
        """A maker's page saves its blocks. After Accept its program has the clock too: a new one there, from Accept or
        from its Undo, goes into the form; one it had already leaves the form alone, which may have been edited since."""
        seconds, key = (program or {}).get("seconds"), (page, label, fn)
        if seconds is None or self._clock_put.get(key, seconds) == seconds:         # none accepted: not this one's to set
            return
        self._clock_put[key] = seconds
        form = modes.read_mode(label, fn)
        if with_clock({}, form)["seconds"] != seconds:
            modes.write_mode(label, fn, dict(form, seconds=str(seconds)))

    # ---- the page -----------------------------------------------------------------------
    def _balance_state(self, job):
        """What the page shows of a balance: how far it is, or what came of it."""
        bal, run = job["balance"], job["run"]
        if bal is None:
            return None
        now = {k: v for k, v in bal.items() if k != "values"}
        if run is not None:
            rep = run["report"] or {}
            now.update(run=run["state"], text=run["text"], n=run["n"], plays=run["plays"], got=rep.get("plays", 0),
                       finished=rep.get("finished", 0), counted=rep.get("counted", 0),
                       games=1 + run["fleet"].playing() if run["fleet"] is not None else 1, note=run["note"])
        return now

    def _balance_say(self, job, **kw):
        """From the worker, which goes on by what it said: every key is there from the start, so a look in between is safe."""
        job["balance"].update(kw)
        self.ctx.loop.post(self._bot_show)

    @rpc
    def bot_balance(self, target=BAL.TARGET, skill=MB.SKILL, scores=False, watch=False):
        """Balance the open mode: other values for its numbers, so that a player as good as ``skill`` finishes it in
        ``target`` percent of the plays; ``scores`` = its scores may change too, so they stay worth what they were."""
        if self._bot_busy():
            return False
        self._save_if_edited()
        page = page_of(self)
        there = page.open()
        if there is None or not page.offered():
            return False
        slug, program, project = there
        try:
            target = max(5, min(95, int(target)))
        except (TypeError, ValueError):
            target = BAL.TARGET
        job = self._bot_job(page, slug, program, project, BAL.PLAYS, skill, watch)
        last = self._bot_kept.get((project, slug))
        if last is not None and last["rep"] is not None and last["skill"] == job["skill"] and \
                last["program"] == job["program"] and BAL.share(last["rep"])[1] >= BAL.LEAST:
            job.update({k: last[k] for k in ("rep", "report", "field", "art", "plays", "n")})
        job.update(state="balancing", text="",
                   balance={"stage": "first" if job["rep"] is None else "search", "round": 0, "rounds": BAL.ROUNDS,
                            "part": 0.0, "target": target, "scores": bool(scores), "kind": "", "why": "", "rows": [],
                            "values": {}, "rate": None, "before": None, "close": False, "accepted": 0})
        self._bot_begin(job, self._balance_work)
        return True

    @rpc
    def bot_accept(self, keys):
        """The open mode with the offered values of ``keys``, for the page to put in; None when it is not the mode that
        was balanced any more. Nothing is saved here."""
        there = page_of(self).open()
        job = self._bot_shown(there)
        if job is None or self._bot_busy() or not job["balance"] or job["balance"]["kind"] != "offer" or \
                there[1] != job["program"]:
            return None
        values = BAL.picked(job["balance"]["values"], keys)
        if not values:
            return None
        if isinstance(there[2], tuple):         # parity: Spike 2 and 3 have the clock in the program itself
            self._clock_put[there[2] + (there[0],)] = job["program"]["seconds"]
        job["balance"].update(kind="accepted", accepted=len(values))
        self._bot_show()
        return BAL.put(job["program"], values)

    @rpc
    def bot_leave(self):
        """Leave the mode as it is: the offer goes, the report stays."""
        job = self._bot_shown(page_of(self).open())
        if job is not None and not self._bot_busy():
            job["balance"] = None
            self._bot_show()

    # ---- the worker ---------------------------------------------------------------------
    def _balance_play(self, job, program):
        """One set of values played in the game: (state, why, report). A game that sticks or quits part way is started
        once more, and its plays count: half an hour of them is not lost to one stuck ball."""
        state, why, rep, tried = self._balance_session(job, program, BAL.PLAYS)
        if state == "failed" and tried and rep is not None and rep.plays and not self._enough(state, rep):
            had = rep.plays
            self._say("Balance: %s The game is started once more." % why)
            state, why, again, _tried = self._balance_session(job, program, BAL.PLAYS - len(had))
            if again is None:
                return state, why, rep
            last = max(p.n for p in had)
            for p in again.plays:
                p.n += last
            again.plays, again.wanted, rep = had + again.plays, BAL.PLAYS, again
        return state, why, rep

    def _balance_session(self, job, program, plays):
        """:meth:`_balance_play` in one start of the game: (state, why, report, did the bot start the game itself?)."""
        run = self._bot_job(job["page"], job["slug"], program, job["project"], plays, job["skill"], job["watch"])
        run["profile"], run["shots"] = job["profile"], copy.deepcopy(job["shots"])      # another mode may be open by now
        run["stop"] = job["stop"]
        if program != job["program"]:
            self._trial = (job["project"], job["slug"], program)
        job["run"] = run
        try:
            state, why, rep = self._bot_session(run)
        finally:
            self._trial = None
            job["run"] = None
        if rep is not None and run["field"] is not None and program == job["program"]:
            job.update(field=run["field"])
        return state, why, rep, run["tried"]

    def _balance_work(self, job):
        bal, state, why, tried = job["balance"], "done", "", []
        try:
            try:
                state, why = self._balance_rounds(job, tried)
            except BAL.Stopped:
                state = "stopped"
            self._balance_offer(job, tried, state)
        except Exception as e:                                      # noqa: BLE001 - said, not lost with the thread
            state, why = "failed", "The bot stopped: %s: %s" % (type(e).__name__, e)
        self._balance_say(job, stage="", part=1.0)
        self._bot_say(job, state=state, text=why or bal["why"] if state == "failed" else "")

    @staticmethod
    def _enough(state, rep):
        """A game that gave up after enough plays has said how hard the mode is; only the user's Stop ends it there."""
        return state == "failed" and rep is not None and BAL.share(rep)[1] >= BAL.LEAST

    def _balance_rounds(self, job, tried):
        """Plays the mode as it is, when no report says how hard it is, then the sets the desk finds. ``tried`` gets
        ``(values, finished, plays, report)`` of each. -> (state, why)"""
        from ..plugins.stern.blocks_sim import Sim
        bal, program, target = job["balance"], job["program"], job["balance"]["target"]
        rep = job["rep"]
        if rep is None:
            state, why, rep = self._balance_play(job, program)
            if rep is not None and rep.plays:
                job.update(rep=rep, report=rep.state(), n=len(rep.plays))
            if state != "done" and not self._enough(state, rep):
                return state, why
        done, plays = BAL.share(rep)
        bal["before"] = [done, plays]
        no = BAL.blocked(program, rep)
        if no:
            self._balance_say(job, kind="cannot", why=no)
            return "done", ""
        if BAL.near(done, plays, target):
            self._balance_say(job, kind="fine")
            return "done", ""
        desk = BAL.Desk(Sim, job["skill"], rep.can, lambda: job["stop"])
        desk.learn(program, rep)
        for n in range(1, BAL.ROUNDS + 1):
            self._balance_say(job, stage="search", round=n, part=0.0)
            desk.fit()
            got = BAL.search(program, target / 100.0, desk, [t[0] for t in tried],
                             lambda part: self._balance_say(job, part=part))
            if not got["values"]:
                break
            self._balance_say(job, stage="play", rows=BAL.rows(program, got["values"]))
            trial = BAL.put(program, got["values"])
            state, why, rep = self._balance_play(job, trial)
            done, plays = BAL.share(rep) if rep is not None else (0, 0)
            if plays >= (BAL.LEAST if state != "done" else 1):
                tried.append((got["values"], done, plays, rep))
            if state != "done" and not self._enough(state, rep):
                return state, why
            if not plays or BAL.near(done, plays, target):
                break
            desk.learn(trial, rep)
        return "done", ""

    def _balance_offer(self, job, tried, state):
        """The set that came closest in the game, when it is closer than the mode is."""
        bal, target = job["balance"], job["balance"]["target"]
        if bal["kind"] or bal["before"] is None or state != "done" and not tried:
            return

        def off(done, plays):
            return abs(100.0 * done / plays - target)
        best = min(tried, key=lambda t: (off(t[1], t[2]), len(t[0])), default=None)
        if best is None or off(best[1], best[2]) >= off(*bal["before"]):
            shot = BAL.no_path(job["rep"]) if not bal["before"][0] else ""
            self._balance_say(job, kind="cannot", rows=[], why=(
                "The bot has no path to %s on this game, so it cannot finish the mode." % shot if shot else
                "No other value of its numbers brings it closer. How hard it is depends on something else, such as "
                "which shots it asks for."))
            return
        values, done, plays, rep = best
        if bal["scores"] and BAL.scores(job["program"]):
            mid = [(r.state().get("score") or {}).get("mid") for r in (job["rep"], rep)]
            percent = BAL.score_percent(*mid)
            if percent != 100:
                values = dict(values, **{BAL.SCORES: percent})
        self._balance_say(job, kind="offer", values=values, rows=BAL.rows(job["program"], values), rate=[done, plays],
                          close=BAL.near(done, plays, target))
