"""The Modes tab's bot (PAD-2554): it plays the open Blocks mode in the emulator many times and says how that went.

The page reads one key, ``bot``: what the bot is doing or found for the open mode (:meth:`BotMixin._bot_show`), and
whether it is offered here at all. One worker thread gets the mode into the emulator (a run of Try it that has it as it
is saved, else a new one) and plays it (:mod:`core.mode_bot_run`) with the emulator's helper, ``tryit.sh bot``."""
import copy
import subprocess
import sys
import threading
import time

from ..core import mode_bot as MB
from ..core import mode_bot_run as MR
from ..core import rigslot
from ..plugins.stern import block_modes as BM
from . import emu_windows
from .tabs.base import rpc

TRY_WAIT_S = 45 * 60
STOP_WAIT_S = 180
NO_FIELD = "The playfield window is closed. It opens again the next time the game starts."
STILL_UP = "The emulator did not stop. Stop it on the Emulate tab."
WATCH_WAIT_S = 60


def log_title(program, slug):
    """The mode's name as the runtime writes it in its log."""
    text = str(program.get("name") or slug.upper())
    text = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)
    return text.replace("\\", "").replace('"', "'")


class BotMixin:
    def _init_bot(self):
        #: a test's stand-in for subprocess.Popen
        self._bot_popen = None
        self._bot = None                        # the job: slug, name, state, text, n, plays, skill, report...
        self._bot_kept = {}                     # (project, slug) -> the last job, for as long as the app is open
        self._bot_card = (None, False)          # the card last asked about, and whether the bot can play on it
        self.set(bot=None)

    # ---- the page -----------------------------------------------------------------------
    def _watch_opened(self, slug, program):
        super()._watch_opened(slug, program)
        self._bot_show()

    def _watch_follow(self):
        super()._watch_follow()
        self._bot_show()                                # another mode, card or maker may be there by now

    def _bot_offered(self):
        if not MB.offered(getattr(self.window, "current_mfr", None)):
            return False
        card = (self.get("emu") or {}).get("card") or ""
        if card != self._bot_card[0]:
            from ..plugins.stern import spike3 as S3
            # parity: PAD-2554 the bot's helper reads Spike 2's switch memory
            self._bot_card = (card, not (card and S3.is_spike3_card(card)))
        return self._bot_card[1]

    def _bot_busy(self):
        return self._bot is not None and self._bot["state"] in ("getting", "playing", "stopping")

    def _bot_show(self):
        """The page's ``bot``: the job that runs, whichever mode it plays, else the open mode's last one."""
        slug, program = self._watch_open
        if not slug or slug != self._code_slug or program is None:
            now = None
        else:
            job = self._bot if self._bot_busy() else self._bot_kept.get((self.project(), slug))
            now = {"offer": self._bot_offered(), "open": slug, "state": "idle"}
            if job is not None:
                now.update({k: job[k] for k in ("slug", "name", "state", "text", "n", "plays", "skill", "report", "watch",
                                                 "note")})
                now["busy"] = job is self._bot and self._bot_busy()
                now["changed"] = job["slug"] == slug and job["program"] != program
        if now != self.get("bot"):
            self.set(bot=now)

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
        if self._bot_busy():
            return False
        self._save_if_edited()
        slug, program = self._watch_open
        if not slug or slug != self._code_slug or program is None or not self._bot_offered():
            return False
        try:
            plays = max(1, min(MB.PLAYS_MAX, int(plays)))
        except (TypeError, ValueError):
            plays = MB.PLAYS
        prof = self._shown or self._profile
        shots = [n for n, _m in prof.shots] if prof is not None else list(self._shot_names)
        for line in MB.needed_shots(program):
            shots += [n for n in line["shots"] if n not in shots]
        job = {"slug": slug, "name": program.get("name") or slug.upper(), "program": copy.deepcopy(program),
               "state": "getting", "text": "Getting the mode into the emulator...", "n": 0, "plays": plays,
               "skill": skill if skill in MB.SKILLS else MB.SKILL, "report": None, "shots": shots,
               "project": self.project(), "watch": bool(watch), "note": "", "stop": False, "tried": False}
        self._bot = job
        self._bot_kept[(job["project"], slug)] = job
        self._bot_show()
        threading.Thread(target=self._bot_work, args=(job,), daemon=True, name="mode-bot").start()
        return True

    @rpc
    def bot_watch(self, on=True):
        """Watch it play: the game at normal speed, with its window and the playfield's in front. Off: fast again."""
        job = self._bot
        if not self._bot_busy():
            return False
        job.update(watch=bool(on), note="")
        if on and job["state"] == "playing":
            self._bot_front(job)
        self._bot_show()
        return True

    def _bot_front(self, job):
        there = emu_windows.to_front()
        job["note"] = NO_FIELD if there and not there["field"] and not rigslot.hidden() else ""

    @rpc
    def bot_stop(self):
        """Stop: what has been played so far is reported."""
        job = self._bot
        if not self._bot_busy() or job["stop"]:
            return
        job["stop"] = True
        if job["tried"] and self._tryit_working and self._tryit["state"] != "starting":
            self.on_try()                               # the same button cancels it
        job.update(state="stopping", text="Stopping...")
        self._bot_show()

    def _bot_close(self):
        """The app closes: the helper goes with it."""
        if self._bot is not None:
            self._bot["stop"] = True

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

    def _bot_has(self, job):
        """The run that is up, when it has this mode as it is saved, with its blocks watched."""
        live = self._tryit_live_now()
        there = ((live or {}).get("watch") or {}).get(job["slug"])
        return live if there and BM.normalize(there["program"]) == job["program"] else None

    def _bot_ready(self, job):
        """A run to play in; job["tried"] = it is the bot's own."""
        if self._bot_ui(lambda: self._tryit["state"] == "live" and self._bot_has(job)):
            return
        if self._bot_ui(lambda: self._tryit_working):
            raise MR.BotError("Try it is still starting the game. Let the bot play once it is up.")
        if self._bot_ui(lambda: bool(self._running_fn())):
            self._bot_say(job, text="Stopping the game on the emulator: it does not have this mode as it is now...")
            self._bot_stop_emulator(job)

        def free():                             # Try it refuses while the last game is still being put away
            st = self._emulate_state() or {}
            return not st.get("busy") and not st.get("up")
        self._bot_wait(job, free, STOP_WAIT_S, STILL_UP)
        job["tried"] = True
        self._bot_ui(self.on_try)

        def look():
            st = self._tryit
            if st["state"] == "live":
                return self._tryit_live_now()
            if st["state"] in ("failed", "ended", "idle") and not self._tryit_working:
                raise MR.BotError("Try it did not start the game: %s" % (
                    st.get("reason") or self.get("tryit_line") or "it says no more."))
            words = "Starting the emulator..." if st["state"] == "starting" else "Building the mode for the emulator..."
            if job["text"] != words and not job["stop"]:
                job["text"] = words
                self._bot_show()
            return None
        self._bot_wait(job, look, TRY_WAIT_S, "Try it took too long to start the game.")
        if not self._bot_ui(lambda: self._bot_has(job)):
            raise MR.BotError("The bot cannot follow this mode in the game: it is too big to watch, or it changed "
                              "while the game started.")

    def _bot_stop_emulator(self, job):
        emu = self._emu()
        if emu is None or not callable(getattr(emu, "stop", None)):
            raise MR.BotError("The game on the emulator could not be stopped. Stop it on the Emulate tab.")
        self._bot_ui(emu.stop)
        self._bot_wait(job, lambda: not self._running_fn(), STOP_WAIT_S, STILL_UP, 1.0)
        time.sleep(0 if self._bot_popen else 2)

    def _bot_live(self, slug):
        """The mode's own numbers, read from the worker while the UI loop writes them."""
        watch = self._watch
        for _i in range(5):
            try:
                return copy.deepcopy(watch.live.get(slug)) if watch is not None else None
            except RuntimeError:                        # it grew just then
                time.sleep(0.01)
        return None

    def _bot_work(self, job):
        proc = rep = None
        state, text = "failed", ""
        slug, program = job["slug"], job["program"]
        try:
            self._bot_ready(job)
            if not job["tried"]:
                self._bot_ui(lambda: self._watch_ask("resume"))     # a game paused from the page never gets ready
            self._bot_say(job, text="Waiting for the game to be ready...")
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            proc = (self._bot_popen or subprocess.Popen)(
                self._rig_cmd("modes/tryit.sh", "bot"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=flags)
            hands = MR.Hands(proc, lambda: job["stop"], lambda: MB.WATCH_SPEED if job["watch"] else MB.SPEED)
            hands.begin(job["shots"])
            self._bot_wait(job, lambda: self._bot_live(slug) is not None, WATCH_WAIT_S,
                           "The game does not say what the mode is doing.", 0.2)
            from ..plugins.stern.blocks_sim import Sim
            there, up = self._bot_ui(lambda: (self._watch.modes[slug], self._tryit_live_now()))
            others = {log_title(m["program"], s): s for s, m in ((up or {}).get("watch") or {}).items() if s != slug}
            rep = MB.Report(program, hands.can, job["skill"], job["plays"])
            brain = MB.Brain(program, Sim(program), hands.can, job["skill"], seed=time.time_ns())

            def tell(n, words):
                self._bot_say(job, n=n, text=words) if not job["stop"] else None

            self._bot_say(job, state="playing", report=rep.state())
            if job["watch"]:
                self._bot_ui(lambda: self._bot_front(job))
            MR.Player(hands, brain, rep, lambda: self._bot_live(slug), slug, log_title(program, slug),
                      (there["vars"], there["timers"]), tell,
                      lambda r: self._bot_say(job, report=r.state()), others=others).run()
            state, text = "done", ""
        except MR.Stopped:
            state = "stopped"
        except (MR.BotError, OSError, subprocess.SubprocessError) as e:
            text = str(e)
        except Exception as e:                                      # noqa: BLE001 - said, not lost with the thread
            text = "The bot stopped: %s: %s" % (type(e).__name__, e)
        if proc is not None:
            self._watch_end(proc)                                   # it puts the speed back, then ends
        if job["tried"]:
            self._bot_say(job, text="Stopping the emulator...")
            self.ctx.loop.post(self._bot_give_back)
        self._bot_say(job, state=state, text=text, report=rep.state() if rep and rep.plays else None)

    def _bot_give_back(self):
        """The run the bot started is over with it."""
        emu = self._emu()
        if emu is not None and callable(getattr(emu, "stop", None)) and (self._running_fn() or self._tryit_working):
            emu.stop()
