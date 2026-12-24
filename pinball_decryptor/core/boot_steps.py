"""PAD-2348: an emulator's start, shown as steps that light in turn.

Shared by every maker: a :class:`Boot` holds the steps, which one is lit and
the words beside it, and only ever moves forward.  What the steps ARE and when
each one is reached is the maker's own reader of its rig
(``plugins/stern/boot_steps.py``), a subclass that calls :meth:`plan`,
:meth:`go`, :meth:`before`, :meth:`stop_at` and :meth:`ready`.

Plain data in and out, no UI and no rig command, so a recorded start can be
replayed through it.
"""

from dataclasses import dataclass

READY = "ready"
START = "start"


@dataclass(frozen=True)
class Step:
    key: str
    label: str      # under the lamp
    words: str      # beside the picture while the step is lit
    pct: int = 0    # the footer's bar while the step is lit


#: before the emulator itself: only there when that work really happens
EDITS = Step("edits", "Your edits", "Preparing your edits…")
COPY = Step("copy", "Copy card", "Copying the card…")
STARTING = Step(START, "Start", "Starting the emulator…", 45)
DONE = Step(READY, "Ready", "Game running", 100)
FRONT = (EDITS, COPY)


def offered(mfr):
    """Does *mfr*'s Emulate tab show its start as steps?"""
    from ..plugins.stern import boot_steps
    return boot_steps.offered(mfr)


class Boot:
    """One start, from the button to a running game."""

    def __init__(self, serial=0):
        self.serial = serial
        self.kind = ""              # the maker's word for the way it starts
        self.steps = [STARTING, DONE]
        self.index = 0
        self.words = STARTING.words
        self.pct = 0
        self.failed = False

    @property
    def key(self):
        return self.steps[self.index].key

    @property
    def done(self):
        return self.key == READY

    @property
    def under_way(self):
        return not (self.done or self.failed)

    def _light(self, index, words="", pct=None):
        step = self.steps[index]
        self.index = index
        self.failed = False
        self.words = words or step.words
        self.pct = max(self.pct, step.pct if pct is None else min(99, int(pct)))
        if step.key == READY:
            self.pct = 100

    def plan(self, kind, middle):
        """The steps between Start and Ready, known only once the rig says how
        it starts.  Lights the first of them."""
        if self.done:
            return
        self.kind = kind
        at = [s.key for s in self.steps].index(START)
        self.steps[at + 1:] = list(middle) + [DONE]
        self.pct = min(self.pct, STARTING.pct)
        self._light(at + 1)

    def before(self, step, words="", pct=None):
        """Work ahead of the start (:data:`FRONT`), put in the row when it
        happens and lit; ``pct`` is how far that work is."""
        keys = [s.key for s in self.steps]
        if keys.index(START) < self.index or self.failed:
            return
        if step.key not in keys:
            at = keys.index(START)
            if step is EDITS:
                at = 0
            self.steps.insert(at, step)
        self.pct = 0
        self._light([s.key for s in self.steps].index(step.key), words, int((pct or 0) * 0.4))

    def before_over(self):
        """The work ahead is done: the emulator itself starts now."""
        at = [s.key for s in self.steps].index(START)
        if self.index < at and not self.failed:
            self._light(at)

    def go(self, key, words="", pct=None):
        """Light *key*.  A step already passed, or not in this start's row,
        changes nothing; the lit one takes the new words."""
        keys = [s.key for s in self.steps]
        if key in keys and keys.index(key) >= self.index and not self.done:
            self._light(keys.index(key), words, pct)

    def ready(self):
        self.go(READY)

    def stop_at(self, words, key=None):
        """It got no further: the lit step stays, marked, with the reason."""
        if self.done:
            return
        if key:
            self.go(key)
        self.failed, self.words = True, words

    def page(self):
        """What the page draws (``static/js/core/bootsteps.js``)."""
        return {"serial": self.serial, "kind": self.kind, "key": self.key, "index": self.index,
                "steps": [{"key": s.key, "label": s.label} for s in self.steps],
                "words": self.words, "failed": self.failed, "done": self.done}
