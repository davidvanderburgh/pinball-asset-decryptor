"""PAD-2348: an emulator's start, shown as steps that light in turn.

Shared by every maker: a :class:`Boot` holds the steps, which one is lit and
the words beside it, and only ever moves forward.  What the steps ARE and when
each one is reached is the maker's own reader of its rig
(``plugins/<maker>/boot_steps.py``), a subclass that calls :meth:`plan`,
:meth:`go`, :meth:`before`, :meth:`stop_at` and :meth:`ready`.  A rig whose
start script prints where it is needs only a table: :class:`LineBoot`.

Plain data in and out, no UI and no rig command, so a recorded start can be
replayed through it.
"""

import importlib
import re
from dataclasses import dataclass

READY = "ready"
START = "start"


@dataclass(frozen=True)
class Step:
    key: str
    label: str      # under the lamp
    words: str      # under the row while the step is lit
    pct: int = 0    # the footer's bar while the step is lit


#: before the emulator itself: only there when that work really happens
EDITS = Step("edits", "Your edits", "Preparing your edits…")
COPY = Step("copy", "Copy card", "Copying the card…")
SETUP = Step("setup", "Set up", "Setting up the emulator (only once)…")
UNPACK = Step("unpack", "Unpack", "Unpacking the game…")
STARTING = Step(START, "Start", "Starting the emulator…", 45)
DONE = Step(READY, "Ready", "Game running", 100)
FRONT = (EDITS, COPY, SETUP, UNPACK)

#: the makers whose plugin has a ``boot_steps`` reader of its rig
READERS = ("stern", "jjp", "spooky", "bof", "dp", "ap", "pb", "cgc", "pedretti",
           "pinball2000")


def offered(mfr):
    """Does *mfr*'s Emulate tab show its start as steps?"""
    if mfr.key not in READERS:
        return False
    reader = importlib.import_module("pinball_decryptor.plugins.%s.boot_steps" % mfr.key)
    return getattr(reader, "offered", lambda _mfr: True)(mfr)


class Boot:
    """One start, from the button to a running game."""

    #: is the rig's status worth asking for more often while this is under way?
    POLLED = True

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
    def ahead(self):
        """Is the lit step work ahead of the start?"""
        return self.index < [s.key for s in self.steps].index(START)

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

    def new_game(self, info):
        """Is *info* about the game of this start?"""
        return True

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


#: a start that loads the last boot's state in place of booting, and its two names
SAVED = Step("saved", "Saved boot", "Loading the saved boot…", 70)
FULL = "Full boot"
FROM_SAVED = "From the saved boot"
_SAVED_RE = re.compile(r"(\[\w+\] )?Starting from the saved boot\b")
_BOOT_RE = re.compile(r"(\[\w+\] )?Booting: ")


class LineBoot(Boot):
    """A start read from what its script prints, by a table.

    :attr:`MIDDLE` is the steps between Start and Ready.  :attr:`RULES` is
    ``(pattern, key, words)``: a line the pattern matches lights the step
    *key*.  *key* may also be a :class:`Step` of :data:`FRONT`'s sort: work
    ahead of the start, which gets its place in the row on the first line that
    PROVES it is being done.  A header the script prints either way must not
    have such a rule.  *words* replaces the step's own when given; a ``%d`` in
    it is the pattern's ``pct`` group, and it may be a function of that number.
    """

    MIDDLE = ()
    RULES = ()
    #: the script ends before the game has got anywhere: Ready comes from the
    #: rig's status (:meth:`status`), not from the script's end
    WAITS = False
    #: status readings in a row without a game that mean it is gone
    GONE_READINGS = 4

    def __init__(self, serial=0):
        super().__init__(serial)
        self._gone = 0
        self.steps[1:1] = self.MIDDLE

    def line(self, text):
        """One line the start printed.  True when it changed what is shown."""
        was = self.page(), self.pct
        if _SAVED_RE.match(text):
            self.plan(FROM_SAVED, [SAVED])
        elif _BOOT_RE.match(text) and self.kind == FROM_SAVED:
            self.plan(FULL, self.MIDDLE)        # that boot would not load
        if text.startswith("project: laying"):
            self.before(EDITS, "Laying your changes over the game…")        # PAD-2770: project.sh
        for pattern, key, words in self.RULES:
            m = re.match(pattern, text)
            if m:
                self._reached(key, words, m.groupdict().get("pct"))
                break
        return (self.page(), self.pct) != was

    def _reached(self, key, words, pct):
        pct = None if pct is None else min(100, int(pct))
        if callable(words):
            words = words(pct)
        elif "%d" in words:
            words %= pct or 0
        if isinstance(key, Step):
            self.before(key, words, pct)
        elif key == START:
            self.before_over()
        else:
            self.go(key, words, pct)

    def up(self, info):
        """Does the rig's status say a game is up?"""
        return info.get("running") == "1"

    def ended(self, up):
        """For :meth:`status`: has the game of this start gone again?  Asked a
        few times over, because a rig starting its game a second time has none
        for a moment.  Marks the step when it has."""
        self._gone = 0 if up else self._gone + 1
        if self._gone >= self.GONE_READINGS:
            self.stop_at("The game closed before it was ready. The log says why.")
        return not up

    def status(self, info):
        """The rig's status, asked once the start script has ended."""
