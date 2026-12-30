"""What the Modes tab's bot (modes_bot.py) asks of the page it is on (PAD-2579): the open mode, a run of the emulator
that has it, the helper's command and how to stop. :class:`SternPage` is Spike 2's and Spike 3's page, with its own Try it
and live runs; :class:`MakerPage` is every other maker's, whose Try it hands a run over to its Emulate tab and is told of
by the watch (modes_blockwatch.py)."""
import copy
import importlib
import os
import re
import time

from ..core import mode_bot as MB
from ..core import mode_bot_fleet as MF
from ..core import mode_bot_run as MR
from ..core import shot_places as SP
from ..plugins.stern import block_modes as BM
from ..plugins.stern.accessibility import is_spike3
from ..plugins.stern import mode_tryit as MT

TRY_WAIT_S = 45 * 60
STOP_WAIT_S = 180
DOWN_S = 40                     # a maker's game that was handed over and is not up by now has ended
STILL_UP = "The emulator did not stop. Stop it on the Emulate tab."
CHANGED = "The bot cannot follow this mode in the game: it is too big to watch, or it changed while the game started."
#: page state -> (its Emulate tab, where its ports are); the ports of None have no numbers its helper could use, so the
#: helper finds a shot's switch by its name
MAKERS = {"jjp": ("emulate_jjp", None), "spk": ("emulate_spooky", "spooky"), "pb": ("emulate_pb", "pb"),
          "bof": ("emulate_bof", "bof"), "apm": ("emulate_ap", None), "dpm": ("emulate_dp", None)}

#: page state -> whose mode module knows its ports, for :meth:`MakerPage.aimed`
PORTS_OF = {"jjp": "jjp", "spk": "spooky", "pb": "pb", "bof": "bof", "apm": "ap", "dpm": "dp"}


def modes_of(page):
    if page in ("apm", "dpm"):          # these two share one module, made for each maker
        from ..plugins import proc_modes
        return proc_modes.maker(PORTS_OF[page])
    return importlib.import_module("..plugins.%s.custom_modes" % PORTS_OF[page], __package__)


FORM_SECONDS = 20               # a maker's runtime takes this when the mode's form gives none


def with_clock(program, form):
    """A maker's program with its clock, which is in the mode's form there and not in its blocks (PAD-2665)."""
    try:
        seconds = int(float(str(form.get("seconds") or "").strip()))
    except (ValueError, OverflowError):
        seconds = FORM_SECONDS
    return dict(program, seconds=max(0, seconds))


def clock_into(path, seconds):
    """The seconds in a copy of a mode's form, whose other lines stay as they are."""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [ln for ln in f.read().splitlines() if ln.partition("=")[0].strip() != "seconds"]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines + ["seconds = %d" % seconds]) + "\n")


def log_title(program, slug):
    """The mode's name as Spike 2's runtime writes it in its log."""
    text = str(program.get("name") or slug.upper())
    text = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)
    return text.replace("\\", "").replace('"', "'")


def slot_of(argv):
    """The rig a launch command is for."""
    return next((int(a[9:]) for a in reversed(argv) if re.fullmatch(r"PAD_SLOT=\d+", a)), 0)


def script_at(argv, name):
    """Where the script ``name`` stands in a command."""
    return next(i for i, a in enumerate(argv) if a.endswith("/" + name))


def beside(argv, name, other, *args):
    """The command with the script ``other`` for ``name``, a path from that one's folder, and ``args`` for its arguments."""
    at = script_at(argv, name)
    return argv[:at] + [argv[at][:-len(name)] + other] + [str(a) for a in args]


class SternPage:
    OTHER = "Stopping the game on the emulator: it does not have this mode as it is now..."
    BUILDS = "Building the mode for the emulator..."

    def __init__(self, tab):
        self.tab = tab

    def open(self):
        """The open mode: (its slug, its program, what it belongs to), or None."""
        t = self.tab
        slug, program = t._watch_open
        return (slug, program, t.project()) if slug and slug == t._code_slug and program is not None else None

    def name(self, slug):
        return None                             # its program has it

    def offered(self):
        return MB.offered(getattr(self.tab.window, "current_mfr", None))

    def profile(self):
        """The open mode's title, kept with the job: another one may be open by the time its picture is asked for."""
        return self.tab._shown or self.tab._profile

    def picture(self, job):
        return self.tab._playfield_of(job["profile"])

    def aimed(self, job):
        """The title's shots and flippers, for a helper that rolls no ball (core/shot_ways.py)."""
        prof = job["profile"]
        # parity: dispatch, Spike 2's helper sends the way its ball really rolled
        if prof is None or not is_spike3(prof):
            return None
        got = self.tab._playfield_marks(prof)
        size = SP.places(prof.game_dir).get("size")
        return dict(got, w=size[0], h=size[1]) if size and got.get("aim") else None

    def shots(self):
        t = self.tab
        prof = t._shown or t._profile
        return [n for n, _m in prof.shots] if prof is not None else list(t._shot_names)

    def _live(self):
        t = self.tab
        if t._watch_s3 and t._s3_slot() is not None:        # parity: dispatch, a Spike 3 run has no hot reload to ask
            return {"watch": t._watch_s3}
        return t._tryit_live_now()

    def has(self, job):
        """The run that is up, when it has this mode as it is saved, with its blocks watched."""
        live = self._live()
        there = ((live or {}).get("watch") or {}).get(job["slug"])
        return live if there and BM.normalize(there["program"]) == job["program"] else None

    def ready(self, bot, job):
        """A run to play in; job["tried"] = it is the bot's own. In the worker, as :meth:`MakerPage.ready` is."""
        t = self.tab
        if bot._bot_ui(lambda: t._tryit["state"] == "live" and self.has(job)):
            # the bot's last run is still up for a moment while it is being put away
            bot._bot_wait(job, lambda: not (t._emulate_state() or {}).get("busy"), STOP_WAIT_S, STILL_UP)
            # and the Emulate tab is not always busy yet while that happens (PAD-2613)
            bot._bot_wait(job, lambda: not self._given_back() or not self.has(job), STOP_WAIT_S, STILL_UP)
            if bot._bot_ui(lambda: t._tryit["state"] == "live" and self.has(job)):
                return
        if bot._bot_ui(lambda: t._tryit_working):
            raise MR.BotError("Try it is still starting the game. Let the bot play once it is up.")
        if bot._bot_ui(self._there):
            bot._bot_say(job, text=self.OTHER)
            self._stop_emulator(bot, job)

        def free():                             # Try it refuses while the last game is still being put away
            st = t._emulate_state() or {}
            return not st.get("busy") and not st.get("up") and not self._there()
        bot._bot_wait(job, free, STOP_WAIT_S, STILL_UP)
        job["tried"] = True
        bot._bot_ui(t.on_try)

        def look():
            st = t._tryit
            if st["state"] == "live":
                return self._live()
            if st["state"] in ("failed", "ended", "idle") and not t._tryit_working:
                raise MR.BotError("Try it did not start the game: %s" % (
                    st.get("reason") or t.get("tryit_line") or "it says no more."))
            bot._bot_words(job, "Starting the emulator..." if st["state"] == "starting" else self.BUILDS)
            return None
        bot._bot_wait(job, look, TRY_WAIT_S, "Try it took too long to start the game.")
        if not bot._bot_ui(lambda: self.has(job)):
            raise MR.BotError(CHANGED)

    def _given_back(self):
        """Is the run that is up the one :meth:`give_back` stopped?"""
        gave = getattr(self.tab, "_bot_gave", None)
        return gave is not None and self._watch() is gave

    def _watch(self):
        """The watch of the run that is up: a new object for each run."""
        t = self.tab
        return getattr(t, "_watch_s3", None) or (getattr(t, "_tryit_live", None) or {}).get("watch")

    def _there(self):
        """A game is up, or its launcher is: a busy computer's status check can miss a game that runs."""
        launched = getattr(self.tab._emu(), "_launched", None)
        return bool(self.tab._running_fn() or (callable(launched) and launched()))

    def _stop_emulator(self, bot, job):
        t = self.tab
        emu = t._emu()
        if emu is None or not callable(getattr(emu, "stop", None)):
            raise MR.BotError("The game on the emulator could not be stopped. Stop it on the Emulate tab.")
        bot._bot_ui(emu.stop)
        bot._bot_wait(job, lambda: not self._there(), STOP_WAIT_S, STILL_UP, 1.0)
        time.sleep(0 if bot._bot_popen else 2)

    def command(self):
        """The helper's command."""
        t = self.tab
        if t._s3_slot() is not None:            # parity: dispatch, each era has its own helper
            from .emulate_rig import spike3_bot_cmd
            return spike3_bot_cmd(t._s3_slot())
        return t._rig_cmd("modes/tryit.sh", "bot")

    def launched(self):
        """The command that started the run, a new list for each one."""
        return getattr(self.tab._emu(), "_run_argv", None)

    def ended(self):
        """The run this app started is over: on Spike 2 its launcher stays for as long as the game runs."""
        emu = self.tab._emu()
        return bool(getattr(emu, "_run_argv", None)) and getattr(emu, "_s3_slot", None) is None and \
            getattr(emu, "_proc", None) is None     # parity: elsewhere the launcher ends once the game is up

    def more(self, job, before):
        """How to start one more of this run's games (:class:`core.mode_bot_fleet.Recipe`); None while the run is not
        started yet (``before``: the launch before it), False when there is one game only."""
        argv = self.launched()
        if argv is None or argv is before and job["state"] == "getting":
            return None
        from . import emulate_rig as rig
        t, env = self.tab, MF.with_env
        if getattr(t._emu(), "_s3_slot", None) is not None:     # parity: dispatch, each era has its own launcher
            at = script_at(argv, "s3launch.sh")
            first, rest = int(argv[at + 2]), argv[at + 4:]
            if "--audio-ctl" in rest:
                i = rest.index("--audio-ctl")
                rest = rest[:i] + rest[i + 2:]
            rest = [a for a in rest if a != "--audio"]
            got = MF.Recipe(lambda n, e: env(argv[:at + 2] + [str(n), str(MF.BACKSTOP_MIN)] + rest, e),
                            lambda n, e: env(rig.spike3_watch_cmd(n), e), lambda n, e: env(rig.spike3_bot_cmd(n), e),
                            lambda n, e: env(rig.spike3_stop_cmd(n), e),
                            lambda n, e: [env(beside(argv, "s3launch.sh", "../bot_rig.sh", "settings3", str(first), str(n)), e)],
                            stays=True, kinds=("slot", "spike3"), but=(first,))
            got.set_room("spike3", beside(argv, "s3launch.sh", "../bot_rig.sh", "room"))
            return got
        first, root, stage = slot_of(argv), "root" in argv, MT.stage_dir(t._tryit_base)
        at = script_at(argv, "watch.sh")

        def prepare(n, e):
            return [env(rig.rig_cmd_root("slot.sh", "up", str(n)), e),
                    env(beside(argv, "watch.sh", "../bot_rig.sh", "settings", first), e),
                    env(t.install_cmd(stage, as_root=root), e)]
        got = MF.Recipe(lambda n, e: env(argv[:at + 1] + [str(MF.BACKSTOP_MIN)], e),
                        lambda n, e: env(t._rig_cmd("modes/tryit.sh", "watch"), e),
                        lambda n, e: env(t._rig_cmd("modes/tryit.sh", "bot"), e),
                        lambda n, e: env(rig.kill_cmd(), e), prepare, stays=True, kinds=("slot", "spike3"), but=(first,))
        got.set_room("spike2", beside(argv, "watch.sh", "../bot_rig.sh", "room"))
        return got

    def facts(self, job):
        """(the mode's name in the watch, its watched facts, its title in the log, {title: name} of the run's others)"""
        slug, there = job["slug"], (self._live() or {}).get("watch") or {}
        return (slug, self.tab._watch.modes[slug], log_title(job["program"], slug),
                {log_title(m["program"], s): s for s, m in there.items() if s != slug})

    def cancel(self):
        """The bot's own Try it, stopped before the game was up."""
        t = self.tab
        if t._tryit_working and t._tryit["state"] != "starting":
            t.on_try()                                      # the same button cancels it

    def give_back(self):
        """The run the bot started is over with it."""
        t = self.tab
        emu = t._emu()
        if emu is not None and callable(getattr(emu, "stop", None)) and (self._there() or t._tryit_working):
            t._bot_gave = self._watch()
            emu.stop()


#: a maker's switch names: the cabinet's, a flipper's, where a ball waits or is lost, and the ones with no name of their own
NOT_A_SHOT = re.compile(
    r"tilt|slam|coin|credit|dbv|bill|button|flipper|eos$|_eos_|trough|shooter|plunge|launch|outlane|drain|menu|volume|dummy"
    r"|door|(^|_)topper|cabinet|interlock|placebo|(^|_)start(_|$)|action|^(up|down|enter|exit|escape|back|select)$"
    r"|^(d?switch_?)?\d+$|^switch_\d+$|unused|spare", re.I)


class MakerPage:
    def __init__(self, tab, page):
        self.tab, self.page = tab, page

    def _state(self):
        return self.tab.get(self.page) or {}

    def _emu(self):
        svc = self.tab.window.service(MAKERS[self.page][0])
        return None if svc is None or getattr(svc, "placeholder", None) else svc

    def open(self):
        st = self._state()
        program = (st.get("blocks") or {}).get("program")
        if not st.get("on") or st.get("kind") != "blocks" or not st.get("open") or not program:
            return None
        return st["open"], with_clock(program, st.get("form") or {}), (self.page, st.get("label"))

    def name(self, slug):
        return next((m.get("name") for m in self._state().get("modes") or [] if m.get("file") == slug), None)

    def offered(self):
        if not MB.offered(getattr(self.tab.window, "current_mfr", None)) or self._emu() is None:
            return False
        if self.page == "spk":
            from ..plugins.spooky import custom_modes as SM
            # parity: a pinHeck game's board only runs in real time, so 20 plays take as long as playing them by hand
            return not SM.is_pinheck(self._state().get("label"))
        return True

    def profile(self):
        return self._state().get("label")

    def picture(self, _job):
        """The app has no picture of these makers' playfields: the helper sends the game's own, where it has one."""
        return None

    def aimed(self, job):
        """As :meth:`SternPage.aimed`: the shots at the places the Playfield page has them."""
        label = job["profile"]
        modes = modes_of(self.page)
        port = modes.load_port(label) if label else None
        return SP.field(port, modes.read_title(label).get("shot_lamp", "")) if port else None

    def shots(self):
        """``{shot: [its switch's number]}``, or the names for the helper to look up."""
        st, where = self._state(), MAKERS[self.page][1]
        names = ((st.get("blocks") or {}).get("choices") or {}).get("shots") or []
        names = [n[0] if isinstance(n, (list, tuple)) else n for n in names]
        program = (st.get("blocks") or {}).get("program") or {}
        asked = {s["hat"].get("shot") for s in program.get("scripts") or [] if isinstance(s.get("hat"), dict)}

        def aimed(n):                           # what a ball can roll into; what the mode itself waits for stays
            return n in asked or not NOT_A_SHOT.search(n)
        names = [n for n in names if aimed(n)]
        if where is None:
            return names
        port = importlib.import_module("..plugins.%s.custom_modes" % where, __package__).load_port(st.get("label")) or {}
        ids = port.get("switch_ids") or {}
        return {n: [ids[n]] for n in list(names) + list(ids) if n in ids and aimed(n)} or names

    def _run(self, job):
        run = self.tab._watch_other
        return run if run is not None and not run.get("over") and (run["page"], run["label"]) == job["project"] else None

    def has(self, job):
        run = self._run(job)
        if run is None or not self.tab._watch_live:
            return None
        watched = run["watched"]
        key = next((k for k, f in watched.files.items() if f == job["slug"]), None)
        if key is None or watched.modes[key]["program"] != watched.normalize(copy.deepcopy(job["program"])):
            return None
        clocks = run.get("clocks")
        if clocks is not None and clocks.get(job["slug"]) != job["program"].get("seconds"):
            return None                         # the same blocks, started with another clock
        return run

    def _asked(self, emu, job):
        """The Emulate tab only looks at its game while it is shown: asked here now and then."""
        if time.monotonic() - job.get("polled", 0) > 3 and not getattr(emu, "_busy", False):
            job["polled"] = time.monotonic()
            emu._poll_now()
        return bool(getattr(emu, "_last_up", False))

    def ready(self, bot, job):
        t, emu = self.tab, self._emu()
        bot._bot_wait(job, lambda: not (getattr(emu, "_busy", False) or getattr(t, "_jjp_proc", None)), STOP_WAIT_S,
                      "The emulator is still starting or stopping a game. Let the bot play once that is done.")
        if bot._bot_ui(lambda: self.has(job)):
            return
        bot._bot_ui(lambda: self._asked(emu, job))
        time.sleep(0 if bot._bot_popen else 3)
        if bot._bot_ui(lambda: self._asked(emu, job)):
            bot._bot_say(job, text="Stopping the game on the emulator: it does not have this mode as it is now...")
            bot._bot_ui(emu._stop_async)
            bot._bot_wait(job, lambda: not emu._busy and not self._asked(emu, job), STOP_WAIT_S, STILL_UP, 1.0)
        job["tried"] = True

        def press():
            t._bot_fast = True                              # its game can run faster than real time
            try:
                ok = getattr(t, self.page + "_try")()
                t.window.select_tab("modes")
                return ok
            finally:
                if not getattr(t, "_jjp_proc", None):       # it builds first, and hands over when that is done
                    t._bot_fast = False
        try:
            ok = bot._bot_ui(press)
        except ValueError as e:
            raise MR.BotError("Try it did not start the game: %s" % e) from None
        if not ok and self.page != "jjp":
            raise MR.BotError("Try it did not start the game. The Emulate tab says why.")
        seen = {"up": time.monotonic()}

        def look():
            if self.has(job):
                return True
            if getattr(t, "_jjp_proc", None):
                bot._bot_words(job, "Building the mode for the emulator...")
                seen["up"] = time.monotonic()
                return None
            t._bot_fast = False
            made = getattr(t, "_jjp_try", None) or {}
            if self.page == "jjp" and made.get("done") and not made.get("ok"):
                raise MR.BotError("Try it did not start the game: %s" % (made.get("msg") or "it says no more."))
            if t._watch_live and self._run(job) is not None:
                raise MR.BotError(CHANGED)
            bot._bot_words(job, "Starting the emulator...")
            if getattr(emu, "_busy", False) or self._asked(emu, job):
                seen["up"] = time.monotonic()
            elif time.monotonic() - seen["up"] > DOWN_S:
                raise MR.BotError("The game did not start. The Emulate tab says why.")
            return None
        bot._bot_wait(job, look, TRY_WAIT_S, "Try it took too long to start the game.", 1.0)

    def command(self):
        """The watch's own helper's command, with the bot's script."""
        run = self.tab._watch_other
        if run is None or callable(run.get("cmd")):
            raise MR.BotError("The game on the emulator ended.")
        return [a.replace("blkwatch.sh", "modebot.sh") if isinstance(a, str) else a for a in run["cmd"]]

    def launched(self):
        return getattr(self._emu(), "_run_argv", None)

    def ended(self):
        return False            # these launchers end once the game is up: a dead game is told by its silence

    def more(self, job, before):
        """As :meth:`SternPage.more`. Only once the first game is up: a second start beside a build that is still being
        unpacked would spoil it."""
        if self.page == "jjp":
            return False        # parity: the rig never runs one title twice, and the USB key answers one copy of it
        argv = self.launched()
        if argv is None or argv is before and job["state"] == "getting" or not self.has(job):
            return None
        run, env, first = self.tab._watch_other, MF.with_env, slot_of(argv)
        emu = os.path.basename(os.path.dirname(argv[script_at(argv, "watch.sh")]))
        if callable(run.get("cmd")):
            return False        # parity: this game is a window of the app's own, which plays in real time
        watch, bot = list(run["cmd"]), self.command()

        def launch(n, e):
            more = ["PAD_SAVES=0"]
            if self.page == "bof":                              # every rig of a title would play from one save
                more.append("BOF_HOME_DIR=/var/tmp/pad-bot/bof-%d" % n)
            return env(argv, e + more)
        got = MF.Recipe(launch, lambda n, e: env(watch, e), lambda n, e: env(bot, e),
                        lambda n, e: env(beside(argv, "watch.sh", "stop.sh"), e),
                        kinds=(emu.replace("_emu", ""),), but=(first,))
        # parity: AP's games with a player of their own (Hot Wheels and later) reach it at one fixed port: one at a time
        port = ["16726"] if emu == "ap_emu" else []
        got.set_room(emu.replace("_emu", ""), beside(argv, "watch.sh", "../bot_rig.sh", "room") + port)
        return got

    def facts(self, job):
        """The makers' runtimes write a mode in their log by its name in the watch."""
        watched = self.tab._watch_other["watched"]
        key = next(k for k, f in watched.files.items() if f == job["slug"])
        return key, watched.modes[key], key, {k: k for k in watched.modes if k != key}

    def cancel(self):
        t, emu = self.tab, self._emu()
        if self.page == "jjp" and getattr(t, "_jjp_proc", None):
            t.jjp_try_cancel()
        elif emu is not None and not getattr(emu, "_go_busy", False):
            emu._stop_async()

    def give_back(self):
        t, emu = self.tab, self._emu()
        t._bot_fast = False
        if t._watch_other is not None:
            t._watch_other["over"] = True                   # still there for a moment, but nothing to play in
        if emu is not None and not getattr(emu, "_go_busy", False):
            emu._stop_async()


def page_of(tab):
    """The page that is on screen."""
    for page in MAKERS:
        if (tab.get(page) or {}).get("on"):
            return MakerPage(tab, page)
    return SternPage(tab)
