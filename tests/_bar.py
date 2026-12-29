"""What the footer sees of a run (PAD-2610): :class:`Bar` hands a pipeline its callbacks and keeps the bar and the step
line; :meth:`Bar.check` fails when either ever went back."""
import threading


class Bar:
    def __init__(self):
        self.bar = []       # the bar's place, 0..1, each time it was told
        self.steps = []     # (step no, of, label)
        self.phases = []
        self.done = None
        self.lines = []
        self._lock = threading.Lock()

    def log(self, text="", level="info", *_a, **_k):
        self.lines.append((level, text))

    def phase(self, index):
        self.phases.append(index)

    def progress(self, cur, total=0, desc=""):
        if total and total > 0:
            with self._lock:
                self.bar.append((min(cur / total, 1.0), desc))

    def finished(self, success, summary=""):
        self.done = (success, summary)

    def step(self, no, of, label, _pct=None):
        with self._lock:
            self.steps.append((no, of, label))

    def cbs(self):
        return self.log, self.phase, self.progress, self.finished

    def check(self, who=""):
        last = 0.0
        for at, words in list(self.bar):
            assert at >= last - 1e-9, "%s: the bar went back from %.1f%% to %.1f%% at %r" % (
                who, last * 100, at * 100, words)
            last = at
        no = 0
        for n, of, label in list(self.steps):
            assert n >= no, "%s: went back from step %d to step %d of %d (%s)" % (who, no, n, of, label)
            assert 1 <= n <= of, "%s: step %d of %d" % (who, n, of)
            no = n

    def check_whole_run(self, who=""):
        self.check(who)
        assert self.done is not None, "%s never ended" % who
        assert self.steps, "%s named no steps" % who
        if self.done[0]:
            assert self.bar and self.bar[-1][0] == 1.0, "%s ended well with the bar at %r" % (who, self.bar[-1:])
