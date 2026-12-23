"""Jobs on threads, their results taken in the order they were handed in.

An extract reads the card on one thread (the readers seek) and decides names
and manifest rows in card order, but decoding a picture and saving its PNG is
work the other cores can do.  :class:`OrderedThreads` runs such jobs beside
the caller and hands each result back on the caller's own thread, in order, so
what the extract writes down is what it wrote one job at a time (PAD-2325).
"""

from __future__ import annotations

import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor


def workers(most=8):
    """Threads for a decoding job here: a core is left for the caller."""
    return max(1, min(most, (os.cpu_count() or 2) - 1))


class OrderedThreads:
    """``with OrderedThreads() as pool: pool.submit(fn, ..., done=cb)``.

    ``cb(result)`` runs on the submitting thread, in submission order.  At
    most *queue* jobs wait or run at once (each may hold a file's bytes);
    :meth:`submit` waits for the oldest past that.  The first error a job
    raised is raised to the caller, by the submit or the drain that reaches
    it.  Leaving the ``with`` waits for every job; leaving it on an error, or
    after :meth:`drop`, drops those not started and waits for the rest, so no
    thread writes a file once the block is over."""

    def __init__(self, threads=None, queue=None):
        n = threads or workers()
        self._room = queue or 2 * n
        self._jobs = deque()                 # [(future, done)], oldest first
        self._pool = ThreadPoolExecutor(n, thread_name_prefix="ordered")

    def submit(self, fn, *args, done=None):
        """Run ``fn(*args)`` on a thread; its future."""
        while self._jobs and (len(self._jobs) >= self._room
                              or self._jobs[0][0].done()):
            self._take()
        fut = self._pool.submit(fn, *args)
        self._jobs.append((fut, done))
        return fut

    def _take(self):
        fut, done = self._jobs.popleft()
        got = fut.result()
        if done is not None:
            done(got)

    def drain(self):
        """Wait for every job handed in so far."""
        while self._jobs:
            self._take()

    def drop(self):
        """Forget the jobs not started yet; wait for those running."""
        for fut, _done in self._jobs:
            fut.cancel()
        self._jobs.clear()
        self._pool.shutdown(wait=True)

    def __enter__(self):
        return self

    def __exit__(self, kind, _err, _tb):
        try:
            if kind is None:
                self.drain()
        finally:
            self.drop()
        return False
