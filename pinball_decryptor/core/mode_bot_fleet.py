"""The bot's extra games (PAD-2664): the same mode on the same card in hidden games beside the first one, which share
its plays (:class:`.mode_bot_run.Numbers`).

:func:`games_for` says how many games a computer carries. :class:`Recipe` is how one more is started: the commands the
first game was started and is played with, for another rig. :class:`Extra` is one of them, from its borrowed rig to
giving it back. An extra game that fails costs nothing but its help: its play goes back and the others go on.
"""
from __future__ import annotations

import collections
import copy
import json
import re
import subprocess
import sys
import threading
import time

from . import mode_bot as MB
from . import mode_bot_run as MR
from . import rigslot
from .block_watch import Watch

#: what one hidden game takes at the bot's speed: (processor cores, GB of memory), measured in play
COST = {"spike2": (2.25, 2.4), "spike3": (2.6, 2.4), "pb": (1.3, 0.6), "spooky": (1.8, 1.4), "bof": (2.7, 1.3),
        "ap": (3.0, 3.1), "dp": (2.0, 1.5)}
SMALL = 8                       # fewer cores than this: one game
KEEP_CORES, KEEP_GB = 1.0, 4.0  # left for everything else
BOOT_S = 300.0                  # an extra game that takes longer to be ready is given up
AGAIN_S = 2.0                   # a helper that found no game yet is asked again
WATCH_S = 60.0
STOP_S = 150.0                  # a launcher still at work is waited for this long, then its game is stopped once more
KEEP_S = 60.0
BACKSTOP_MIN = 120              # a rig that can ends its game by itself after this
QUIET = ("PAD_HIDDEN=1", "PAD_VISIBLE=0", "PAD_AUDIO=0", "PAD_SELECT=0", "PAD_WARM=0", "PAD_PLAYFIELD=0", "PAD_SOUNDLOG=0",
         "PAD_REWIND=0", "PAD_SWAP_VBLANKS=4")          # nobody sees it: 15 frames a second
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")



def offered(mfr):
    """Can this maker's games share the plays (one on Stern: the era that is open)?"""
    if mfr is None or not MB.offered(mfr):
        return False
    # parity: dispatch, Stern's eras are measured one by one; JJP's rig runs one copy of a title, for its USB key
    return (mfr.current_era if mfr.key == "stern" else mfr.key) in COST


def idle_cores(sample=1.0):
    """The PC's processors that had nothing to do just now, as a number of cores; None where that cannot be asked."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    def idle():
        ft = wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(ft), None, None):
            return None
        return (ft.dwHighDateTime << 32 | ft.dwLowDateTime) / 1e7
    a, at = idle(), time.monotonic()
    time.sleep(sample)
    b = idle()
    return None if a is None or b is None else max(0.0, (b - a) / (time.monotonic() - at))


def games_for(cost, cores, free_gb, plays, busy=0, idle=None):
    """How many games play at once. ``cores`` and ``free_gb`` are those of the Linux the games run in, ``cost`` one of
    :data:`COST` (None: one game), ``busy`` the games of others that run there now, ``idle`` :func:`idle_cores`: a PC
    with other work gets fewer games, but a second one always helps."""
    if cost is None or cores < SMALL:
        return 1
    by_cores = (cores - KEEP_CORES) / cost[0] - busy
    if idle is not None:
        by_cores = min(by_cores, max(2, 1 + idle / cost[0]))
    by_memory = (free_gb - KEEP_GB) / cost[1]
    return max(1, min(int(by_cores), int(by_memory), plays, 1 + rigslot.SLOTS_MAX))


def room_of(text):
    """(cores, free GB) off bot_rig.sh's "room" line; (0, 0) when it did not say."""
    m = re.search(r"^room (\d+) (\d+)", text or "", re.M)
    return (int(m[1]), int(m[2]) / 1024.0) if m else (0, 0.0)


def with_env(argv, more):
    """The command with ``more`` ("NAME=value") set last in its ``env``, in place of what it said of those names."""
    names = {e.split("=", 1)[0] for e in more}
    argv = list(argv)
    at = next((i for i, a in enumerate(argv) if a in ("env", "/usr/bin/env")), None)
    if at is None:
        at = argv.index("bash")
        return argv[:at] + ["env"] + list(more) + argv[at:]
    end = at + 1
    while end < len(argv) and _ASSIGN.match(argv[end]):
        end += 1
    kept = [e for e in argv[at + 1:end] if e.split("=", 1)[0] not in names]
    return argv[:at + 1] + kept + list(more) + argv[end:]


def on_leash(argv, script):
    """The stop command, run by ``script`` (bot_rig.sh) once its stdin ends."""
    at = argv.index("bash")
    return argv[:at + 1] + [script, "leash"] + argv[at + 1:]


class Recipe:
    """How one more game is started on rig ``n``: each a function of ``(n, env)`` that gives the command, ``env`` being
    what it must carry. ``prepare`` gives a list of them, run one after another before ``launch``. ``stays``: the
    launcher runs as long as its game, else it ends (with 0) once that is up. ``kinds``: :func:`.rigslot.borrow`'s."""

    def __init__(self, launch, watch, bot, stop, prepare=None, stays=False, kinds=("slot",), but=()):
        self.launch, self.watch, self.bot, self.stop = launch, watch, bot, stop
        self.prepare = prepare or (lambda _n, _env: [])
        self.stays, self.kinds, self.but = stays, kinds, but
        self.cost = self.room = None
        self.leash = ""

    def set_room(self, emulator, room):
        """``emulator``: its line in :data:`COST`; ``room``: the command that says what its Linux has (bot_rig.sh)."""
        self.cost, self.room, self.leash = COST.get(emulator), room, room[room.index("room") - 1]


class Fleet:
    """What the games of one report share. ``say(text)`` is a line in the log; ``had``: the numbers played already."""

    def __init__(self, wanted, shots, stopped, say=lambda _t: None, had=()):
        self.numbers, self.shots = MR.Numbers(wanted, had), shots
        self.stopped, self.say = stopped, say
        self.lock = threading.RLock()
        self.begun = threading.Event()          # the first game is about to play: ``facts`` is there
        self.over = threading.Event()           # nothing more is played: every extra game goes
        self.facts = None                       # (its slug in the watch, its names, its log title, the others, the modes)
        self.report = self.program = None
        self.told = lambda _r: None
        self.extras = []

    def begin(self, facts, report, program, told):
        self.facts, self.report, self.program, self.told = facts, report, program, told
        self.begun.set()

    def add(self, extra):
        with self.lock:
            if self.over.is_set():
                return False
            self.extras.append(extra)
        extra.thread.start()
        return True

    def playing(self):
        """The extra games that play now."""
        return sum(1 for e in list(self.extras) if e.playing)

    def alive(self):
        return [e for e in list(self.extras) if e.thread.is_alive()]

    def rest(self):
        """The first game is lost: until the others have played it all, or none of them is left. True: all played."""
        while not self.numbers.over():
            if self.stopped():
                raise MR.Stopped()
            if not any(e.helps() for e in self.extras):
                return False
            time.sleep(0.2)
        return True

    def close(self, wait=0.0):
        """Every extra game is stopped; ``wait`` = seconds to see them gone."""
        with self.lock:
            self.over.set()
        end = time.monotonic() + wait
        for e in list(self.extras):
            e.let_go()
        for e in list(self.extras):
            if e.thread.is_alive() and wait:
                e.thread.join(max(0.0, end - time.monotonic()))


class Extra:
    """One extra game: a thread of its own from the rig it borrows to the one it gives back."""

    hands_of = MR.Hands

    def __init__(self, fleet, recipe, number, skill, popen=None, run=None):
        self.fleet, self.recipe, self.number, self.skill = fleet, recipe, number, skill
        self.flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        self.popen, self.run = popen or subprocess.Popen, run or subprocess.run
        self.playing = False
        self.lost = False                       # it is on its way out: no more help from it
        self.slot = None
        self.who = (rigslot.label() or "PAD") + "-bot"
        self.game = self.leash = None
        self.tail = collections.deque(maxlen=6)
        self.watch = None
        self.watch_lock = threading.Lock()
        self.thread = threading.Thread(target=self._work, daemon=True, name="mode-bot-extra-%d" % number)

    # ---- small things -------------------------------------------------------------------
    def helps(self):
        return self.thread.is_alive() and not self.lost

    def _gone(self):
        """Nothing for it to do any more: the bot is over, or the last play was handed out before it was up."""
        f = self.fleet
        return f.over.is_set() or f.stopped() or not self.playing and f.numbers.all_out()

    def _check(self):
        if self._gone():
            raise MR.Stopped()

    def _env(self):
        return ["PAD_SLOT=%d" % self.slot, "PAD_LABEL=" + self.who]

    def _pipe(self, cmd, **kw):
        return self.popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          encoding="utf-8", errors="replace", **self.flags, **kw)

    def _keep(self):
        while not self._done.wait(KEEP_S):
            rigslot.keep(self.slot, self.who, self.recipe.kinds[0])

    def live(self, slug):
        with self.watch_lock:
            return copy.deepcopy(self.watch.live.get(slug)) if self.watch is not None else None

    # ---- its life -----------------------------------------------------------------------
    def _work(self):
        r = self.recipe
        self.slot = rigslot.borrow(self.who, "a bot plays a Blocks mode", r.but, r.kinds)
        if self.slot is None:
            return
        self._done = threading.Event()
        threading.Thread(target=self._keep, daemon=True, name="mode-bot-keep").start()
        try:
            self._play()
        except MR.Stopped:
            pass
        except (MR.BotError, OSError, subprocess.SubprocessError) as e:
            self._say_lost(str(e))
        except Exception as e:                                      # noqa: BLE001 - said, not lost with the thread
            self._say_lost("%s: %s" % (type(e).__name__, e))
        finally:
            self.playing, self.lost = False, True
            try:
                self._stop()
            finally:
                self._done.set()
                rigslot.give_back(self.slot, self.who, r.kinds[0])

    def _say_lost(self, why):
        if not self._gone():
            tail = " | ".join(self.tail)
            self.fleet.say("The bot's game %d is out, the others go on: %s%s" % (
                self.number, why, " (%s)" % tail if tail else ""))

    def _play(self):
        r, f = self.recipe, self.fleet
        for cmd in r.prepare(self.slot, self._env()):
            self._check()
            got = self.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                           **self.flags)
            if got.returncode:
                raise MR.BotError("its rig could not be made ready: %s" % (got.stdout or b"").decode("utf-8", "replace")[-300:].strip())
        self._check()
        self.leash = self._pipe(on_leash(r.stop(self.slot, self._env()), r.leash))
        self.game = self.popen(r.launch(self.slot, self._env() + list(QUIET)), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="replace", **self.flags)
        threading.Thread(target=self._drain, args=(self.game,), daemon=True, name="mode-bot-launch").start()
        end = time.monotonic() + BOOT_S
        self._up(end)
        proc, hands = self._hands(end)
        try:
            while not f.begun.wait(0.2):
                hands.look()
            self._played(hands)
        finally:
            _end(proc)

    def _played(self, hands):
        """Its share of the plays, once the first game has begun."""
        f = self.fleet
        slug, names, title, others, modes = f.facts
        self.watch = Watch(copy.deepcopy(modes))
        watch = threading.Thread(target=self._watch, daemon=True, name="mode-bot-watch")
        watch.start()
        hands.until(lambda: self.live(slug) is not None, 0.0, None, WATCH_S)
        if self.live(slug) is None:
            raise MR.BotError("it does not say what the mode is doing")
        from ..plugins.stern.blocks_sim import Sim
        brain = MB.Brain(f.program, Sim(f.program), hands.can, self.skill, seed=time.time_ns() + self.number * 7919)
        self._check()
        self.playing = True
        f.say("The bot's game %d plays too." % self.number)
        MR.Player(hands, brain, f.report, lambda: self.live(slug), slug, title, names, None, f.told,
                  others=others).run(f.numbers, joins=True)

    def _drain(self, proc):
        try:
            for line in proc.stdout:
                self.tail.append(line.strip()[:160])
        except (OSError, ValueError):
            pass

    def _up(self, end):
        """A launcher that ends once its game is up is waited for."""
        while not self.recipe.stays:
            rc = self.game.poll()
            if rc is not None:
                if rc:
                    raise MR.BotError("the game did not start (%s)" % rc)
                return
            self._check()
            if time.monotonic() > end:
                raise MR.BotError("the game took too long to start")
            time.sleep(0.2)

    def _hands(self, end):
        """The helper, asked again until it finds the game."""
        while True:
            self._check()
            proc = self._pipe(self.recipe.bot(self.slot, self._env()))
            hands = self.hands_of(proc, self._gone, lambda: MB.SPEED,
                             lambda: self.recipe.stays and self.game.poll() is not None)
            hands.shared = lambda: True
            try:
                hands.begin(self.fleet.shots)
                return proc, hands
            except MR.BotError as e:
                _end(proc)
                if time.monotonic() > end or self.recipe.stays and self.game.poll() is not None:
                    raise MR.BotError("the game did not start: %s" % e) from None
                time.sleep(AGAIN_S)
            except BaseException:
                _end(proc)
                raise

    def _watch(self):
        """Reads the game's own block watch into :attr:`watch` for as long as this game plays."""
        while not self._done.is_set() and not self.lost:
            proc = self._pipe(self.recipe.watch(self.slot, self._env()))
            threading.Thread(target=self._watch_until, args=(proc,), daemon=True, name="mode-bot-watch-end").start()
            try:
                for line in proc.stdout:
                    try:
                        said = json.loads(line)
                    except ValueError:                              # what WSL itself prints around a command
                        continue
                    if isinstance(said, dict) and not said.get("live"):
                        with self.watch_lock:
                            self.watch.feed(said)
            except (OSError, ValueError):
                pass
            _end(proc)
            self._done.wait(AGAIN_S)

    def _watch_until(self, proc):
        while not self.lost and not self._done.is_set() and proc.poll() is None:
            time.sleep(0.2)
        _end(proc)

    def let_go(self):
        """The leash is let go: the rig stops the game, also when this app is gone by then."""
        leash = self.leash
        if leash is not None:
            try:
                leash.stdin.close()
            except (OSError, ValueError):
                pass

    def _stop(self):
        if self.leash is None:
            return
        self.let_go()
        try:
            self.leash.wait(STOP_S)
        except subprocess.TimeoutExpired:
            self.leash.kill()
        if self.game is None or self.game.poll() is not None:
            return
        # it was still being started when the stop came: waited for, then stopped once more
        if _gone_by(self.game, 20.0 if self.recipe.stays else STOP_S) and self.recipe.stays:
            return
        self.run(self.recipe.stop(self.slot, self._env()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, timeout=STOP_S, **self.flags)
        if not _gone_by(self.game, 15.0):
            self.game.kill()


def _gone_by(proc, seconds):
    try:
        proc.wait(seconds)
        return True
    except subprocess.TimeoutExpired:
        return False


def _end(proc):
    """Its stdin closed: a helper ends by itself."""
    try:
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    try:
        proc.wait(6)
    except subprocess.TimeoutExpired:
        proc.kill()
    except OSError:
        pass
