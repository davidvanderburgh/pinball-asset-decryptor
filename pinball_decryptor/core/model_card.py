"""PAD-2707: the one way to run a model on the graphics card, with the processor behind it.

What runs on a card is Microsoft's DirectML build of onnxruntime, the way :mod:`core.stem_card` found to be safe: the
model as a few small ones run one after the other (:class:`Chain`), and a note on disk while a card is in use, so a card
that failed or took the PC with it is not used again.  What a new model needs to use a card:

- a :class:`Job`, which names its note and the feature;
- a worker process whose main calls :func:`serve`.  Only one of the two libraries is ever loaded in a process, so the
  worker for the card and the one for the processor are two processes;
- a :class:`Helper` in the app, which starts the right one, and the processor's when the card fails.  Answers that were
  already given are kept, so nothing is done twice.

Measure a new model on a card before its feature uses one: the voices of :mod:`core.voice_groups` were slower there, so they
use the worker and the helper without a job, on the processor only.
"""

import contextlib
import json
import os
import subprocess
import sys
import threading
import time

from . import stem_card, stem_split
from .transcribe_worker import WhisperWorker, WhisperWorkerError

CardFailed = stem_split.CardFailed


class Job:
    """A kind of work a card can do.  *note*: the file that says how a card did with it, see :func:`stem_card._started`;
    a card that fails at one kind of work still does the others, but one that failed to split a song is left alone by
    all: it is the same library and the same card.  *what* and *work* name it in :func:`stem_card.fetch`'s message."""

    def __init__(self, note, what, work):
        self.note, self.what, self.work = note, what, work

    def download_size(self):
        """Bytes to download before a card can be used; 0 without such a card."""
        return stem_card.download_size(self.note, stem_card.NOTE)

    def fetch(self, progress=None, cancel=None, log=None):
        return stem_card.fetch(progress, cancel, log, self.what, self.work)

    def begin(self):
        """``(card, library)`` to work on, noted as in use, or None: the processor does it."""
        card = stem_card.chosen(self.note, stem_card.NOTE)
        library = stem_card.library() if card is not None else None
        if library is None:
            return None
        try:
            stem_card._started(card, self.note)
        except OSError:
            return None                                     # no note, no card
        return card, library

    def trusted(self):
        """Whether the card in use gave the right result before."""
        return stem_card.trusted(self.note)

    def finished(self, checked=False):
        """The card in use did nothing wrong."""
        stem_card.finished(checked, self.note)

    def failed(self, card, why):
        stem_card._failed(card, why, self.note)


# ------------------------------------------------------------------- the app's side
class Worker(WhisperWorker):
    """A process whose main is :func:`serve`."""

    def answers(self, items):
        """What the worker says about *items*, line by line."""
        yield self.request({"items": items})
        while True:
            yield self._receive()

    def end(self):
        """The process is gone, and its pipes with it."""
        try:
            self.process.kill()
        except OSError:
            pass
        try:
            self.process.wait(10)               # one that hangs in the card's driver may stay
        except subprocess.TimeoutExpired:
            pass
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass


class Helper:
    """A model in a process of its own, on the graphics card when one can, else on the processor.  Not for two threads
    at once, but :meth:`stop` may come from any.

    *start(use)* starts a :class:`Worker`: on the processor when *use* is None, else on the ``(card, library)`` it is.
    *doing* is the work in the log's words ("listen to the callouts").  Fewer items than *least* are not worth waking
    a card for.  Without a *job* it is always the processor.  *error*: a kind of :class:`WhisperWorkerError`, raised with a sentence for the user."""

    def __init__(self, job, start, doing, log=None, least=1, error=WhisperWorkerError):
        self.job, self.doing, self.least, self.error = job, doing, least, error
        self.log = log or (lambda text: None)
        self.card = self._worker = None
        self.answered = self.closed = False
        self._begin = start
        self._asked = None                      # since when an answer is waited for
        self._silent = 0.0                      # how long there was no answer when it was stopped
        self._lock = threading.Lock()           # stop() against a new process

    def each(self, items):
        """``(number, answer)`` of each of *items* as it comes, in any order."""
        left = dict(enumerate(items))
        while left:
            if self._worker is None:
                self._open(len(left))
            order = list(left)
            try:
                with contextlib.closing(self._ask([left[i] for i in order])) as answers:
                    for at, got in answers:
                        del left[order[at]]
                        yield order[at], got
                if left:
                    raise self.error("Not everything was answered.")
            except CardFailed as e:
                self._card_over(e, e.again)

    def _open(self, count):
        if self.card:                           # its worker was ended in the middle of an earlier :meth:`each`
            self.card = None
            self.job.finished(checked=self.answered)
        use = self.job.begin() if self.job and count >= self.least and not self.closed else None
        if use:
            self.card = use[0]
            self.log("Using the graphics card (%s) to %s." % (self.card[1], self.doing))
            try:
                self._start(use)
            except self.error as e:
                if self.closed:
                    raise
                self._card_over(e, True)
        else:
            self._start(None)

    def _start(self, use):
        if self.closed:
            raise self.error("Stopped.")
        worker = self._begin(use)
        with self._lock:
            self._worker = worker
            if self.closed:                     # stopped while it started
                worker.process.kill()

    def _card_over(self, why, again):
        """The card could not do it; the processor's worker starts.  *again*: it was not the card's fault."""
        card, self.card = self.card, None
        if again:
            self.job.finished()
            self.log("The graphics card could not %s this time, so the processor does it: %s" % (self.doing, why))
        else:
            self.job.failed(card, why)
            self.log("The graphics card could not %s, so the processor does it, now and from now on: %s"
                     % (self.doing, why))
        self._end()
        self._start(None)

    def _ask(self, items):
        worker, card, limit = self._worker, self.card, stem_card.PATIENCE
        over, hung, whole = threading.Event(), [], False

        def _watch():
            while not over.wait(min(1, limit / 4)):
                since = self._asked
                if since is not None and time.monotonic() - since > limit:
                    hung.append(True)
                    worker.process.kill()
                    return
        if card:
            threading.Thread(target=_watch, daemon=True, name="pad-card-watch").start()
        try:
            self._asked = time.monotonic()
            for reply in worker.answers(items):
                self._asked = None
                if "card" in reply:
                    raise CardFailed(reply["card"], bool(reply.get("again")))
                if "error" in reply:
                    whole = True
                    raise self.error(reply["error"])
                if "end" in reply:
                    whole = True
                    return
                if "at" in reply:
                    self.answered = self.answered or reply["got"] is not None
                    yield reply["at"], reply["got"]
                self._asked = time.monotonic()
        except WhisperWorkerError as e:         # it is gone, or it said so itself
            if self.closed:
                raise self.error("Stopped.") from e
            if card and not whole:
                code = worker.process.poll()
                raise CardFailed("no answer for %d seconds" % limit if hung else
                                 str(e) if code is None else "the worker stopped (exit %s)" % code) from e
            raise
        finally:
            over.set()
            if not whole:                       # it may still be answering this
                self._end()
            self._asked = None

    def _end(self):
        with self._lock:
            worker, self._worker = self._worker, None
        if worker is not None:
            worker.end()

    def stop(self):
        """End the process, whatever it is doing, from any thread; an :meth:`each` at work raises *error*."""
        with self._lock:
            since = self._asked
            if not self.closed and since is not None:
                self._silent = time.monotonic() - since
            self.closed = True
            if self._worker is not None:
                try:
                    self._worker.process.kill()
                except OSError:
                    pass

    def close(self):
        self.stop()
        self._end()
        card, self.card = self.card, None
        # stopped while the card had not answered for long: it may well hang, so its note stays
        if card and self._silent < stem_card.PATIENCE / 2:
            self.job.finished(checked=self.answered)


# ---------------------------------------------------------------- the worker's side
def _own_stdout():
    """The answers get a stdout of their own: libraries print."""
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    try:
        os.dup2(2, 1)
    except OSError:                             # no stderr either
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 1)
        os.close(null)
    return out


def serve(job, name, open_model, card=False):
    """The main of a worker.  *open_model()* gives the function that does a list of items: a generator of ``(number,
    answer)``, or None now and then while it is busy with something other than the card.  *name* is the worker in an
    error message.  The model opens at the first items when it goes on a *card*, so that a card that hangs there is
    waited for no longer than one that hangs later."""
    out = _own_stdout()

    def say(**reply):
        out.write(json.dumps(reply) + "\n")
        out.flush()
    do = None
    try:
        if not card:
            try:
                do = open_model()
            except Exception as e:              # noqa: BLE001
                say(fatal="The %s could not start: %s" % (name, e))
                return 1
        say(ready=True)
        for line in sys.stdin:
            fault = None
            try:
                if do is None:
                    do = open_model()
                for got in do(json.loads(line)["items"]):
                    try:
                        say(**({"beat": 1} if got is None else {"at": got[0], "got": got[1]}))
                    except OSError as e:
                        raise _AppGone() from e
            except _AppGone:
                raise
            except Exception as e:              # noqa: BLE001
                fault = e
            if fault is None:
                say(end=1)
            elif card:
                say(card=str(fault) or type(fault).__name__, again=stem_card.worth_another_try(fault))
            else:
                say(error="The %s failed: %s" % (name, fault))
    except (_AppGone, OSError):
        pass
    if card:
        job.finished()                          # the app was closed meanwhile: no fault of the card
    return 0


class _AppGone(Exception):
    """Nobody reads the answers any more."""


class Chain:
    """A model as small ones, run one after the other.  *model*: its bytes; *takes*: ``{name: shape}`` of what goes in;
    *pieces*: what each small one hands on, ``((name, shape), ...)``; *make(bytes)* opens a small one, on a card
    :func:`stem_card.on_card` gives it."""

    def __init__(self, make, model, takes, pieces):
        known, self.runs = dict(takes), []
        for outs in pieces:
            small, ins = stem_split.cut(model, outs, known)
            self.runs.append((make(small), ins, outs))
            known.update(outs)

    def run(self, feeds):
        """The values the last small model hands on, for *feeds* ``{name: array}``."""
        have, got = dict(feeds), []
        for ort, ins, outs in self.runs:
            got = ort.run([(n, have[n]) for n in ins], outs)
            have.update((name, a) for (name, _shape), a in zip(outs, got))
        return got
