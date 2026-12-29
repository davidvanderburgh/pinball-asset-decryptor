"""One progress bar for a whole run, that never goes backwards.

DragonRR (2026-12-07): "the progress bar which shows the user what is going on during extractions and writes I think is
very out of date with the latest features ... work out a plan for making it properly reflect progress! - no long delays
where there is no movement whilst work is being done."  (Plan: PLAN-progress-bar.md, PR 1 of 4.)

Today every step of a run sends its own 0-100, so the bar jumps back at each step and its time-left estimate starts
over; a step that cannot count leaves the bar where the last one put it (an Extract of a 17 GB Heisei card sat at
"Decoding sound 2534/2534, 100%" for 4 min 40 s while it decoded the music banks).

A :class:`ProgressPlan` is the run's list of steps, each with a share of the bar.  A pipeline says which step it is in
(:meth:`step`), how far through it is (:meth:`count`), or, for a job that cannot count, that it is still working
(:meth:`pulse`: the bar creeps on the time the step is expected to take, held short of the step's end, and the line
shows the time spent).  The plan turns that into:

- ``progress_cb(done, 1000, words)``: the whole run as one bar, forward only (the old callback, so nothing else in the
  app has to change to get a bar that no longer jumps back);
- ``step_cb(step_no, step_of, label, step_pct)``: "step N of M" and the step's own name and progress, for the line
  under the bar (``BasePipeline.set_step_cb``; the footer shows it when the app wires it).

How long each step took is kept (:class:`StepTimes`), so the next run of the same kind sizes each step's share by how
long it really takes on this PC, and the time-left estimate for the whole run fits.
"""

import json
import logging
import math
import os
import threading
import time

log = logging.getLogger(__name__)

#: the bar's resolution: progress_cb(done, SCALE, words)
SCALE = 1000
#: a pulsing step creeps towards, never past, this much of the room left in its share
PULSE_CAP = 0.95
#: how often a pulsing step moves the bar
PULSE_EVERY_S = 0.5
#: a watched step whose bar has not moved for this long starts to creep
QUIET_S = 2.0
#: counts fill a step short of its end: the rest is a tail the watchdog creeps through when the step goes on after its
#: last count (PR 4: the Write's grown sound bank counted to 100%, then re-pointed the play tables for 30 s with nothing
#: moving).  The tail is this much of the step, but never more than TAIL_BAR of the whole bar, so a big step that ends
#: on its last count moves on with a nudge, not a jump
TAIL_STEP = 0.08
TAIL_BAR = 0.01
#: how many past runs of a step are kept
KEEP_RUNS = 5
#: the estimate is the median of the latest this many (PR 4: of 5, two slow runs took three clean ones to forget)
ESTIMATE_RUNS = 3
#: the least share of the bar a step has
MIN_SHARE = 0.005


def times_path():
    override = os.environ.get("PAD_PROGRESS_TIMES")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "pinball_decryptor", "progress_times.json")


class StepTimes:
    """How long each step of each kind of run took, the last :data:`KEEP_RUNS` times.  One small file:
    ``{"<run kind>": {"<step key>": [seconds, ...]}}``."""

    _lock = threading.Lock()

    def __init__(self, path=None):
        self.path = path or times_path()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def seconds(self, kind):
        """``{step key: typical seconds}`` for run *kind* (the median of the latest :data:`ESTIMATE_RUNS` runs)."""
        out = {}
        for key, runs in (self.load().get(kind) or {}).items():
            runs = [float(r) for r in runs if isinstance(r, (int, float)) and r >= 0]
            runs = sorted(runs[-ESTIMATE_RUNS:])
            if runs:
                out[key] = runs[len(runs) // 2]
        return out

    def record(self, kind, took):
        """Add one run's ``{step key: seconds}``."""
        if not took:
            return
        with self._lock:
            data = self.load()
            steps = data.setdefault(kind, {})
            for key, secs in took.items():
                runs = [r for r in steps.get(key, []) if isinstance(r, (int, float))]
                runs.append(round(float(secs), 2))
                steps[key] = runs[-KEEP_RUNS:]
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=1)
                os.replace(tmp, self.path)
            except OSError:
                log.exception("saving %s", self.path)


def shares(steps, learned=None):
    """Each step's share of the bar (fractions adding to 1), in order.

    *steps* is ``[(key, label, share), ...]`` with the shares a starting guess (any scale).  *learned* is
    ``{key: seconds}`` from earlier runs: a step with a time is sized by it; a step without one is sized by its guess,
    scaled to the learned ones (the median seconds-per-share of the steps that have times), so a new step neither
    swamps the bar nor vanishes from it."""
    learned = learned or {}
    guess = [max(0.0, float(s)) for _k, _l, s in steps]
    rates = sorted(learned[k] / g for (k, _l, _s), g in zip(steps, guess) if k in learned and g > 0)
    rate = rates[len(rates) // 2] if rates else None
    sizes = []
    for (key, _l, _s), g in zip(steps, guess):
        if key in learned and rate is not None:
            sizes.append(max(0.0, float(learned[key])))
        else:
            sizes.append(g * rate if rate is not None else g)
    total = sum(sizes)
    if total <= 0:
        return [1.0 / len(steps)] * len(steps) if steps else []
    # every step keeps a sliver of the bar (MIN_SHARE), so one that took no time last time still shows it ran
    out = [max(s / total, MIN_SHARE) for s in sizes]
    total = sum(out)
    return [s / total for s in out]


class ProgressPlan:
    """The steps of one run and where the run is in them.  See the module note.

    *kind* names the kind of run for :class:`StepTimes` (``"stern-spike2-extract"``).  *steps* is
    ``[(key, label, share), ...]``.  Pass ``times=None`` to keep nothing (tests); the default keeps them in
    :func:`times_path`.  *clock* is for tests.

    *watch* (PLAN-progress-bar.md PR 2): a step whose bar has not moved for :data:`QUIET_S` creeps on its own
    (:meth:`check_quiet`) - inside a counted job only as far as the next count is expected to take it, so a pause never
    hands one job the room of the next."""

    def __init__(self, kind, steps, progress_cb, step_cb=None, times="default", clock=time.monotonic, watch=False):
        if not steps:
            raise ValueError("a plan needs at least one step")
        keys = [st[0] for st in steps]
        if len(set(keys)) != len(keys):
            raise ValueError("step keys must differ: %r" % keys)
        self.kind = kind
        #: PLAN-progress-bar.md PR 3: a step may carry a 4th item, the slice ``(lo, hi)`` of an old 0-100 bar its code
        #: still counts in (the Stern Write engine: the sounds 30-75); :meth:`progress` reads that slice as the step's
        #: own 0-100.  *lo* None: from the step's first count (a stage that starts at different places)
        self.slices = {st[0]: st[3] for st in steps if len(st) > 3 and st[3]}
        self.steps = [tuple(st[:3]) for st in steps]
        self._progress = progress_cb
        self._step_cb = step_cb
        self._times = StepTimes() if times == "default" else times
        self._clock = clock
        learned = self._times.seconds(kind) if self._times else {}
        self._learned = learned
        self.share = shares(self.steps, learned)
        self._start = [sum(self.share[:i]) for i in range(len(self.steps))]
        self._index = -1
        self._step_t0 = None
        self._took = {}
        self._run = 0.0                      # the bar, 0..1, forward only
        self._step_frac = 0.0
        self._words = ""
        self._lock = threading.RLock()
        self._pulse = None                   # (expect_s, words, t0) while a step pulses
        self._ticker = None
        self._stop = threading.Event()
        self._watch = bool(watch)
        self._skipped = set()                # steps that will not run (:meth:`skip`)
        #: finished or closed: a run that starts again needs a new plan
        self.over = False
        #: counts as they come (PhaseAdapter sets it: it maps its own counts onto the step)
        self.raw_counts = False
        self._reset_counting()

    def _reset_counting(self):
        self._slice_lo = None
        self._moved_at = self._clock()       # when the bar last moved for a count or a step
        self._count_base = None              # the step's progress when its counting began (a creep may go before)
        self._count_f = 0.0                  # the last count's own fraction
        self._count_n = None                 # the last count's total
        self._count_k = 0                    # how many counts have moved the bar
        self._interval = None                # the usual time between counts that moved the bar

    # ---------------------------------------------------------------- reading
    @property
    def fraction(self):
        """How far through the whole run the bar is, 0..1."""
        return self._run

    @property
    def index(self):
        return self._index

    @property
    def number(self):
        """The running step's number among the steps this run has ("step N"); 0 before the first one."""
        return self._index + 1 - sum(1 for i in self._skipped if i < self._index)

    def expected(self, key):
        """Seconds step *key* took last time (the median kept), or None."""
        return self._learned.get(key)

    def guess_seconds(self, key):
        """How long step *key* should take: its time kept from earlier runs; else its first guess, scaled by how the
        steps with times compare with their guesses (with none, the guess is taken as seconds)."""
        if key in self._learned:
            return self._learned[key]
        guess = {k: float(g) for k, _l, g in self.steps}
        rates = sorted(self._learned[k] / guess[k] for k in self._learned if guess.get(k))
        rate = rates[len(rates) // 2] if rates else 1.0
        return max(1.0, guess.get(key, 60.0) * rate)

    # ---------------------------------------------------------------- steps
    def step(self, key, words=""):
        """Start step *key*.  Steps passed over (not run this time) count as done: the bar moves past them.

        The bar is never worth a failed run: a step this plan does not have, or one before the step running (a run
        that goes back over its ground), is left out - the bar stays where it is.  Returns whether the step started."""
        with self._lock:
            try:
                i = self._find(key)
            except KeyError:
                log.debug("progress plan %s: no step %r", self.kind, key)
                return False
            if i < self._index:
                log.debug("progress plan %s: step %r after %r", self.kind, key, self.steps[self._index][0])
                return False
            if i == self._index:
                if words:
                    self.say(words)
                return True
            self._end_step()
            self._index, self._step_t0, self._step_frac, self._words = i, self._clock(), 0.0, str(words or "")
            self._pulse = None
            self._reset_counting()
            self._send(self._start[i])
            self._start_ticker()
            return True

    def skip(self, *keys):
        """Steps that will not run this time (a card with no music modes' banks, a category not ticked): their share
        of the bar goes to the steps still to come, so the bar does not sit short of them and then jump over them, and
        "step N of M" counts only the steps that run.  A step already started, or unknown, is left as it is."""
        with self._lock:
            known = {k for k, _l, _s in self.steps}
            drop = {self._find(k) for k in keys if k in known}
            drop = {i for i in drop if i > self._index} - self._skipped
            if not drop:
                return
            self._skipped |= drop
            first = self._index + 1
            end = (self._start[self._index] + self.share[self._index]) if self._index >= 0 else 0.0
            later = [i for i in range(first, len(self.steps)) if i not in self._skipped]
            total = sum(self.share[i] for i in later)
            for i in range(first, len(self.steps)):
                self.share[i] = (self.share[i] * (1.0 - end) / total) if i in later and total > 0 else 0.0
            if not later and self._index >= 0:
                self.share[self._index] = 1.0 - self._start[self._index]     # the step running is the last one
            for i in range(max(first, 1), len(self.steps)):
                self._start[i] = self._start[i - 1] + self.share[i - 1]
            if self._index >= 0:
                self._send(self._run)

    def count(self, done, total, words=None):
        """*done* of *total* through the step running.  A count that does not move the bar (the same count with new
        words, or one a creep has already passed) changes the words and lets a creep go on."""
        with self._lock:
            self._need_step()
            frac = (min(max(float(done), 0.0), float(total)) / float(total)) if total and total > 0 else 0.0
            if self.raw_counts:
                self._pulse = None
                if words is not None:
                    self._words = str(words)
                self._step_frac = max(self._step_frac, frac)
                self._send(self._start[self._index] + self.share[self._index] * self._step_frac)
                return
            if self._count_base is None:
                self._count_base = self._step_frac      # a creep before the first count: counting goes on from there
            mapped = self._count_base + (max(self._count_top(), self._count_base) - self._count_base) * frac
            self._count_f, self._count_n = frac, (total if total and total > 0 else None)
            if mapped <= self._step_frac + 1e-9:
                if self._pulse is not None:
                    self.pulse_words(words if words is not None else self._pulse[1])
                else:
                    self.say(words if words is not None else self._words)
                return
            now = self._clock()
            gap = now - self._moved_at
            self._interval = gap if self._interval is None else 0.7 * self._interval + 0.3 * gap
            self._moved_at = now
            self._count_k += 1
            self._pulse = None
            if words is not None:
                self._words = str(words)
            self._step_frac = mapped
            self._send(self._start[self._index] + self.share[self._index] * self._step_frac)

    def progress(self, done, total, words=""):
        """The old ``progress(done, total, words)`` call on the step running: a count, or (no total) a creep."""
        with self._lock:
            if self._index < 0:
                self.step(self.steps[0][0])
            if not total or total <= 0:
                self.pulse(words or self._words)
                return
            sl = self.slices.get(self.steps[self._index][0])
            if sl:
                f = min(max(float(done), 0.0), float(total)) / float(total) * 100.0
                lo, hi = sl
                if lo is None:
                    lo = self._slice_lo = f if getattr(self, "_slice_lo", None) is None else self._slice_lo
                done, total = (max(0.0, min(f, hi) - lo), hi - lo) if hi > lo else (0.0, 0.0)
                if total <= 0:
                    self.say(words or self._words)
                    return
            self.count(done, total, words if words else None)

    def say(self, words):
        """New words for the step running; the bar stays."""
        with self._lock:
            self._words = str(words or "")
            if self._index >= 0:
                self._send(self._run)

    def pulse(self, words="", expect_s=None, ceil=None):
        """The step running cannot count: creep the bar on the time it is expected to take (*expect_s*, else the time
        it took last time, else a minute), held under :data:`PULSE_CAP` of the step, until the next :meth:`count`,
        :meth:`step` or :meth:`finish`.  The words get the time spent added ("Resizing the card · 0:41").  *ceil*: how
        far through the step it may creep (default its end)."""
        with self._lock:
            self._need_step()
            key = self.steps[self._index][0]
            expect = expect_s or self.guess_seconds(key)
            top = 1.0 if ceil is None else min(1.0, max(self._step_frac, float(ceil)))
            self._pulse = (float(expect), str(words or ""), self._clock(), self._step_frac, top)
            self._tick()
            self._start_ticker()

    def check_quiet(self):
        """The watchdog's check: a step whose bar has not moved for :data:`QUIET_S` creeps.  Inside a counted job, only
        as far as the next count is expected to take it, at the pace the counts have come."""
        with self._lock:
            if self._index < 0 or self._pulse is not None:
                return
            if self._clock() - self._moved_at < QUIET_S:
                return
            if self._count_n and self._count_f >= 1.0 - 1e-9:
                # every count is in but the step goes on: creep through the tail, on the step's own time
                key = self.steps[self._index][0]
                self.pulse(self._words, expect_s=max(5.0, self.guess_seconds(key)))
            elif self._count_n:
                base = self._count_base or 0.0
                # the next count is expected one usual step on: a count of items moves 1 of n, a count of bytes (the
                # music banks, PR 2) moves a bank's worth - PR 4: "1 of n" bytes held the creep on the bar for 21 s
                step = max(1.0 / self._count_n, self._count_f / self._count_k if self._count_k else 0.0)
                top = base + (max(self._count_top(), base) - base) * min(1.0, self._count_f + step)
                self.pulse(self._words, expect_s=max(2.0, (self._interval or 10.0) * 1.5), ceil=top)
            else:
                self.pulse(self._words)

    def _start_ticker(self):
        if (self._pulse is not None or self._watch) and (self._ticker is None or not self._ticker.is_alive()):
            self._stop.clear()
            self._ticker = threading.Thread(target=self._tick_loop, name="progress-pulse", daemon=True)
            self._ticker.start()

    def pulse_words(self, words):
        """New words for a step that is pulsing; the creep goes on (its clock is not restarted)."""
        with self._lock:
            if self._pulse is None:
                self.say(words)
                return
            expect, _w, t0, base, top = self._pulse
            self._pulse = (expect, str(words or ""), t0, base, top)
            self._tick()

    def finish(self, record=True):
        """The run is done: the bar goes to the end and, when *record*, each step's time is kept for next time.  A run
        that failed or was canceled should pass ``record=False`` (its times would mislead the next estimate)."""
        with self._lock:
            self.over = True
            self._end_step()
            self._pulse = None
            self._stop.set()
            self._run = max(self._run, 1.0)
            if self._progress is not None:
                self._progress(SCALE, SCALE, self._words)
            took, self._took = dict(self._took), {}
        if record and self._times and took:
            self._times.record(self.kind, took)
        return took

    def close(self):
        """Stop pulsing without finishing (a failed or canceled run)."""
        with self._lock:
            self.over = True
            self._pulse = None
            self._stop.set()

    # ---------------------------------------------------------------- inside
    def _find(self, key):
        for i, (k, _l, _s) in enumerate(self.steps):
            if k == key:
                return i
        raise KeyError("no step %r in this plan" % key)

    def count_top(self):
        """How far through the step running its last count puts it (the rest is the tail, see :data:`TAIL_STEP`)."""
        with self._lock:
            return self._count_top()

    def _count_top(self):
        share = self.share[self._index] if self._index >= 0 else 1.0
        return 1.0 - min(TAIL_STEP, TAIL_BAR / share if share > 0 else TAIL_STEP)

    def _need_step(self):
        if self._index < 0:
            raise RuntimeError("call step() before counting")

    def _end_step(self):
        if self._index >= 0 and self._step_t0 is not None:
            key = self.steps[self._index][0]
            self._took[key] = self._took.get(key, 0.0) + max(0.0, self._clock() - self._step_t0)
        self._step_t0 = None

    def _tick(self):
        p = self._pulse
        if p is None or self._index < 0:
            return
        expect, words, t0, base, top = p
        spent = max(0.0, self._clock() - t0)
        # an easing that is quick at first and slows as it goes: about 63% of the room left at the expected time, never
        # all of it, so however far the step already is the bar still creeps
        frac = base + (top - base) * PULSE_CAP * (1.0 - math.exp(-spent / max(expect, 0.5)))
        self._step_frac = max(self._step_frac, frac)
        self._words = ("%s · %s" % (words, _clock_words(spent))) if words else _clock_words(spent)
        self._send(self._start[self._index] + self.share[self._index] * self._step_frac)

    def _tick_loop(self):
        while not self._stop.wait(PULSE_EVERY_S):
            with self._lock:
                if self._pulse is not None:
                    self._tick()
                elif self._watch:
                    self.check_quiet()
                else:
                    return

    def _send(self, run):
        self._run = min(1.0, max(self._run, run))
        if self._progress is not None:
            self._progress(int(round(self._run * SCALE)), SCALE, self._words)
        if self._step_cb is not None and self._index >= 0:
            label = self.steps[self._index][1]
            gone = self._skipped - {self._index}
            try:
                self._step_cb(self.number, len(self.steps) - len(gone), label, int(round(self._step_frac * 100)))
            except Exception:                               # noqa: BLE001 - the footer is never worth a failed run
                log.exception("step callback")


def _clock_words(secs):
    secs = int(secs)
    if secs >= 3600:
        return "%d:%02d:%02d" % (secs // 3600, secs // 60 % 60, secs % 60)
    return "%d:%02d" % (secs // 60, secs % 60)


#: each job inside a step (a fresh 0-100) gets this much of the step that is left
JOB_ROOM = 0.85
#: the most of a step a learned first job may fill, so a run that does more after it than the last one did (a card
#: with music banks after one without) still has room to creep
FIRST_ROOM_CAP = 0.95


class QuietPlan:
    """The plan of a run that is part of another run's bar (:attr:`BasePipeline.plan_progress` off - the flash's own
    Write, PR #74 review): every call is taken and does nothing, so the run's ``plan.step(...)`` lines need no ifs."""

    over = False

    def step(self, key, words=""):
        return False

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


class PhaseAdapter:
    """A plan fed by a pipeline that only knows its step chips and plain ``progress(done, total, words)``.

    The chips become the plan's steps (``phase(i)``).  A step often runs several jobs one after another, each counting
    0-100 again (an Extract's "Decode audio" derives the audio keys, decodes the sounds, then the music banks): a count
    that drops back starts a new job, which gets :data:`JOB_ROOM` of what is left of the step, so the bar keeps moving
    instead of holding at the step's end.  ``total <= 0`` (no count known) pulses.  And a watchdog pulses any step that
    has said nothing for :data:`QUIET_S`, so the bar never sits still while work is done."""

    def __init__(self, plan, watch=True, ranges=None, first=0):
        self.plan = plan
        plan.raw_counts = True
        #: where chip 0 is in the plan: a Write has the checks and conversions made ahead of its pipeline before it
        self.first = first
        #: {step index: (lo, hi[, room])}: a step whose caller counts a slice of one old 0-100 bar (the Stern engine
        #: counts the videos as 5-13 of 100, say) has the slice read as the step's own 0-100; *room* is how much of the
        #: step that first job fills, when the step is known to do more after it (the Stern sounds, then the music)
        self._ranges = {i + first: tuple(r) for i, r in (ranges or {}).items()}
        self._lock = threading.RLock()
        self._base = 0.0            # the step's progress when the current job started
        self._room = JOB_ROOM       # how much of the step the current job may fill
        self._f0 = 0.0              # the job's own fraction when it started
        self._last_f = 0.0
        self._counted = False       # a job of this step has counted
        self._words = ""
        self._quiet_since = None
        self._pulsing = False
        self._step_t0 = None        # when the step running started
        self._first_live = False    # the step's first job is still the one counting
        self._first_end = None      # when the step's first job last counted, once a second job started
        self._count_t = None        # when the current job last counted
        self._stop = threading.Event()
        self._watch = None
        if watch:
            self._watch = threading.Thread(target=self._watch_loop, name="progress-watch", daemon=True)
            self._watch.start()

    @property
    def over(self):
        return self.plan.over

    def phase(self, index):
        """Chip *index* lit."""
        if index >= 0:
            self._start(index + self.first)

    def step(self, key, words=""):
        """Start the step *key*: one that is not a chip (the checks before a Write, a move after it)."""
        for i, st in enumerate(self.plan.steps):
            if st[0] == key:
                self._start(i, words)
                return True
        return False

    def skip(self, *indexes):
        """Chips that will not light this run: "step N of M" counts without them."""
        self.plan.skip(*(self.plan.steps[i + self.first][0] for i in indexes
                         if 0 <= i + self.first < len(self.plan.steps)))

    def _start(self, i, words=""):
        with self._lock:
            if not 0 <= i < len(self.plan.steps):
                return
            key, label = self.plan.steps[i][0], self.plan.steps[i][1]
            if i == self.plan.index:
                return                                  # the same chip again: the step and its words go on
            if i < self.plan.index:
                # PAD-2610: a step gone back to (JJP extracts a second time when its cached image is bad): the bar and
                # the number stay on the later step, and what it counts is one more job there - not a count from the
                # step's start, which would hold the bar until it had caught up
                self._words = str(words or label)
                self._pulsing = False
                self._first_live = False
                self._new_job(0.0)
                self.plan.say(self._words)
                self._quiet_since = self.plan._clock()
                return
            self._close_step()
            # steps passed over have no part in this run (nothing to convert before a Write): their share goes to the
            # ones that do, or the bar would open a third of the way along
            self.plan.skip(*(s[0] for s in self.plan.steps[self.plan.index + 1:i]))
            # PR #74 review: a new step starts with its own name for words, so a quiet start never shows the last
            # step's line with a clock running ("Reading image.bin · 0:02" under "Extract video")
            self.plan.step(key, words or label)
            self._words = str(words or label)
            self._pulsing = False
            self._new_job(0.0, step_start=True)
            self._quiet_since = self.plan._clock()

    def progress(self, done, total, words=""):
        with self._lock:
            if self.plan.index < 0:
                self.plan.step(self.plan.steps[0][0])
                self._new_job(0.0, step_start=True)
            if words:
                self._words = str(words)
            if not total or total <= 0:
                self._quiet_since = self.plan._clock()
                self._pulsing = True
                self.plan.pulse(self._words)
                return
            f = min(max(float(done), 0.0), float(total)) / float(total)
            lo, hi = self._ranges.get(self.plan.index, (0.0, 1.0))[:2]
            if hi > lo and lo <= f <= hi:
                f = (f - lo) / (hi - lo)
            if self._counted and abs(f - self._last_f) < 1e-9:
                # new words, the same count (the Stern engine names each texture while its bar stays at 15): the line
                # changes, and a quiet step's creep goes on - "quiet" is a bar that has not moved, not a silent one
                if self._pulsing:
                    self.plan.pulse_words(self._words)
                else:
                    self.plan.say(self._words)
                return
            self._quiet_since = self.plan._clock()
            if not self._counted:
                self._new_job(0.0, first=True)          # the step's first count (a pulse may have gone before it)
            elif f < self._last_f - 0.05:
                if self._first_live:
                    self._first_live, self._first_end = False, self._count_t
                self._new_job(f)                        # a count that drops back: the step's next job
            elif self._pulsing:
                # the same job counting again after a pause the watchdog filled: it goes on from where the creep got
                # to, towards the same end it had, so a pause never hands one job the room the next ones need
                end = self._base + self._room
                cur = self.plan._step_frac
                self._base, self._f0, self._room = cur, self._last_f, max(0.0, end - cur)
            # a count still at the start (the Stern engine says 15 of 100 as "Decode audio" opens, before any sound) is
            # not yet a job: the job that really counts next is still the step's first
            self._counted = self._counted or f > 0.0
            self._pulsing = False
            self._last_f = f
            self._count_t = self.plan._clock()
            # a job that starts at its own end (a last "2534/2534" just after a pulse began) has nothing left to fill
            span = (f - self._f0) / (1.0 - self._f0) if self._f0 < 1.0 else 0.0
            step = self._base + self._room * max(0.0, span)
            self.plan.count(step * SCALE, SCALE, words if words else None)

    def close(self):
        """:class:`ProgressPlan`'s name for :meth:`stop`: the app holds either kind."""
        self.stop()

    def stop(self):
        self._stop.set()
        with self._lock:
            self._close_step()
        self.plan.close()

    def _first_key(self):
        return "%s.first" % self.plan.steps[self.plan.index][0]

    def _close_step(self):
        """PR #74 review: keep how much of a step with a planned first job (the Stern sounds before the music banks)
        that job took, so the next run fills the step by it: a stock card has no music banks, and the sounds held to
        the planned 30% made the bar leap at the step's end and the step's time-left several times too long."""
        if self.plan.index < 0 or self._step_t0 is None or len(self._ranges.get(self.plan.index, ())) <= 2:
            return
        spent = self.plan._clock() - self._step_t0
        # the first job ends at its last count: a second job may only name its items while the count stands still
        # (the Stern textures and Radium pictures after the pictures), so the step's end is not the first job's
        end = self._first_end if self._first_end is not None else self._count_t
        if spent >= 1.0 and end is not None:
            self.plan._took[self._first_key()] = round(min(1.0, max(0.0, (end - self._step_t0) / spent)), 3)
        self._step_t0 = None

    def _new_job(self, f0, step_start=False, first=False):
        if step_start:
            self._counted = False
            self._step_t0, self._first_live, self._first_end, self._count_t = self.plan._clock(), True, None, None
        cur = 0.0 if step_start else self.plan._step_frac
        self._base, self._f0, self._last_f = cur, f0, f0
        # a step that is one slice of the old bar ending before its end (the Stern videos, 5-13) is that one job: it
        # fills the step.  Elsewhere more jobs may follow, so each leaves them room.
        r = self._ranges.get(self.plan.index, (0.0, 1.0))
        if (step_start or first) and len(r) > 2:
            learned = self.plan.expected(self._first_key())
            planned = float(r[2]) if learned is None else min(FIRST_ROOM_CAP, max(float(r[2]) / 3, learned))
            self._room = max(0.0, planned - cur)
        elif (step_start or first) and r[1] < 1.0:
            self._room = 1.0 - cur
        else:
            self._room = (1.0 - cur) * JOB_ROOM

    def _watch_loop(self):
        while not self._stop.wait(PULSE_EVERY_S):
            self.check_quiet()

    def check_quiet(self):
        """Pulse the step when it has said nothing for :data:`QUIET_S` (the watchdog's check)."""
        with self._lock:
            if self._pulsing or self._quiet_since is None or self.plan.index < 0:
                return
            if self.plan._clock() - self._quiet_since >= QUIET_S:
                self._pulsing = True
                self.plan.pulse(self._words)


#: what the app does before a Write's pipeline runs (App._run_pipeline_with_audio): the steps it names, first in the
#: plan of every maker's Write
WRITE_STEPS = (
    ("preflight", "Checking the build can be made", 2),
    ("stage_audio", "Converting your sounds", 5),
    ("stage_video", "Converting your videos", 30),
    ("stage_images", "Converting your pictures", 5),
)


class PlannedRun:
    """What puts a pipeline's run on one bar (PAD-2610: every maker's Extract and Write).

    A pipeline names its steps on the class: :attr:`PLAN_KIND` and :attr:`PLAN_PHASES`, a line per step chip.  Its
    ``run`` calls :meth:`begin_plan` and nothing else changes: the chips it lights are the steps, and the plain
    ``progress(done, total, words)`` calls count within them.  A base that names its callbacks differently says so in
    :attr:`PLAN_CALLBACKS`."""

    #: the attributes holding the chip, progress and done callbacks
    PLAN_CALLBACKS = ("_phase_cb", "_progress", "_done")
    #: names the kind of run its step times are kept under, "jjp-extract"
    PLAN_KIND = None
    #: ``(label, share)`` for each step chip in order, or ``(label, share, (lo, hi))`` for a chip whose code counts
    #: that slice of one 0-100 bar.  The share is a first guess at the step's time against the others'
    PLAN_PHASES = ()
    #: ``(key, label, share)`` steps before the first chip (a Write's: :data:`WRITE_STEPS`) and after the last one
    PLAN_BEFORE = ()
    PLAN_AFTER = ()
    #: the done callback still has work to do (a move to the chosen folder): it calls :meth:`end_plan` itself
    PLAN_ENDS_LATE = False
    # PR #74 review: False for a pipeline another one runs inside itself (the flash's "keep my network settings"
    # Write calls ``_run`` directly, so its ``_done`` never stops a plan's watchdog on a failure, and its step
    # times would be kept as a whole Write's): it then reports plain progress, as before plans
    plan_progress = True
    # DragonRR (2026-12-07, PLAN-progress-bar.md): "step N of M" and the step's own name for the line under the
    # bar.  None until the App wires it via ``set_step_cb``.
    _step_cb = None
    _phase_plan = None
    _plan_raw = None

    def set_step_cb(self, cb):
        """Wire the step callback (``cb(step_no, step_of, label, step_pct)``) a :meth:`progress_plan` reports to."""
        self._step_cb = cb

    def _was_cancelled(self):
        c = getattr(self, "_cancelled", None)
        if c is None:
            c = getattr(self, "cancelled", False)
        return bool(c.is_set() if hasattr(c, "is_set") else c)

    def progress_plan(self, kind, steps, times="default", watch=False):
        """A :class:`ProgressPlan` for this run: one bar for the whole run that never goes backwards, "step N of M"
        under it, and each step's time kept for the next run's estimate.  *steps* is ``[(key, label, share), ...]``."""
        step_cb = lambda *a: self._step_cb(*a) if self._step_cb is not None else None  # noqa: E731
        return ProgressPlan(kind, steps, self._raw_callbacks()[1], step_cb=step_cb, times=times, watch=watch)

    def _raw_callbacks(self):
        """The three callbacks as the pipeline was given them: a run started again gets a new plan over these, not
        over the last plan's."""
        if self._plan_raw is None:
            self._plan_raw = tuple(getattr(self, name) for name in self.PLAN_CALLBACKS)
        return self._plan_raw

    def begin_plan(self):
        """Start the plan the class declares, once a run: first thing in ``run``, or before it by the app, for the
        checks and conversions it makes ahead of a Write.  None for a class that declares none (it names its steps
        itself, :meth:`use_plan`) and for a run that is part of another's bar."""
        if not self.PLAN_PHASES or not self.plan_progress:
            return None
        if self._phase_plan is None or self._phase_plan.over:
            try:
                self.plan_phases(self.PLAN_KIND, self.PLAN_PHASES, before=self.PLAN_BEFORE, after=self.PLAN_AFTER)
            except Exception:                               # noqa: BLE001 - the bar is never worth a failed run
                log.exception("starting the progress plan %s", self.PLAN_KIND)
        return self._phase_plan

    def plan_step(self, key):
        """Start a step that has no chip (one of :attr:`PLAN_AFTER`)."""
        if self._phase_plan is not None:
            self._phase_plan.step(key)

    def plan_skip(self, *chips):
        """These step chips will not light this run, so "step N of M" leaves them out."""
        if self._phase_plan is not None:
            self._phase_plan.skip(*chips)

    def end_plan(self, success):
        """The run is over: the bar goes to its end and the step times are kept, when it went well.  Once a run; the
        done callback does it unless :attr:`PLAN_ENDS_LATE`."""
        adapter = self._phase_plan
        if adapter is None or adapter.over:
            return
        adapter.stop()
        if success and not self._was_cancelled():
            adapter.plan.finish(record=True)

    def plan_phases(self, kind, steps, times="default", watch=True, before=(), after=()):
        """Put this run's step chips and plain progress calls on one plan (:class:`PhaseAdapter`):
        the bar covers the whole run and never goes back, "step N of M" shows under it, a step that goes quiet keeps
        moving, and each step's time is kept for the next run.  *steps* is ``[(chip label, share), ...]`` in chip
        order, or ``(chip label, share, (lo, hi))`` for a chip whose code counts a slice of one old 0-100 bar;
        *before* and *after* are ``(key, label, share)`` steps with no chip.  It takes over the pipeline's chip,
        progress and done callbacks.  None, and nothing taken over, when :attr:`plan_progress` is off."""
        if not self.plan_progress:
            return None
        phase_cb, _progress, done_cb = self._raw_callbacks()
        rows = list(before) + [(str(i), s[0], s[1]) for i, s in enumerate(steps)] + list(after)
        plan = self.progress_plan(kind, rows, times=times)
        ranges = {i: s[2] for i, s in enumerate(steps) if len(s) > 2 and s[2]}
        adapter = PhaseAdapter(plan, watch=watch, ranges=ranges, first=len(before))
        self._phase_plan = adapter

        def _phase(index):
            phase_cb(index)
            adapter.phase(index)

        def _done(success, summary):
            if success and self.PLAN_ENDS_LATE:
                done_cb(success, summary)
                self.end_plan(True)
                return
            self.end_plan(success)
            done_cb(success, summary)
        for name, cb in zip(self.PLAN_CALLBACKS, (_phase, adapter.progress, _done)):
            setattr(self, name, cb)
        return adapter

    def use_plan(self, kind, steps, times="default"):
        """A run that names its own steps (PLAN-progress-bar.md PR 2): a watched
        :class:`ProgressPlan` of *steps* ``[(key, label, share), ...]`` in run order.  The step
        chips stay as they are; the progress callback becomes the plan's ``progress`` (a count on the
        step running, or a creep), and the end of the run finishes the plan (its times kept when it went well).
        Steps not run this time are passed over.  Returns the plan; the run calls ``plan.step(key)``.  With
        :attr:`plan_progress` off (a run that is part of another run's bar) the plan does nothing and the progress
        and end are left as they are, as :meth:`plan_phases` does."""
        if not self.plan_progress:
            self.plan = QuietPlan()
            return self.plan
        done_cb = self._raw_callbacks()[2]
        self.plan = plan = self.progress_plan(kind, steps, times=times, watch=True)

        def _done(success, summary):
            if success and not self._was_cancelled():
                plan.finish(record=True)
            else:
                plan.close()
            done_cb(success, summary)
        for name, cb in zip(self.PLAN_CALLBACKS[1:], (plan.progress, _done)):
            setattr(self, name, cb)
        return plan
