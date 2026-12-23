"""Run one function over several files at once, on a few threads (PAD-2327).

For work that leaves the interpreter lock while it runs: reading, writing and
checksumming a file, or waiting for ffprobe.  Most of these are "read ahead"
steps, which only fill a memo the ordinary code asks afterwards, so the answers
are the same ones and only the time changes."""

import os
import threading

#: how many at once, at most: more than this only makes a disk seek
WORKERS = 6


def each(fn, items, workers=WORKERS, name="side-by-side"):
    """``[fn(item), ...]`` in the items' order.  The first error is raised."""
    items = list(items)
    if len(items) < 2:
        return [fn(it) for it in items]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))),
                            thread_name_prefix=name) as pool:
        return list(pool.map(fn, items))


def ahead(fn, paths, workers=WORKERS, name="read-ahead"):
    """Call *fn* on each of *paths* for what it leaves in a memo, the biggest
    file first so the others go by while it is read.  A path is taken once, and
    one that fails here is left for the ordinary code to meet and report."""
    def size(path):
        try:
            return os.path.getsize(path)
        except (OSError, TypeError, ValueError):
            return -1

    def one(path):
        try:
            fn(path)
        except Exception:                                   # noqa: BLE001
            pass
    sized = [(size(p), p) for p in dict.fromkeys(paths) if p]
    todo = [p for n, p in sorted(sized, key=lambda it: -it[0]) if n >= 0]
    if len(todo) > 1:                 # one alone gains nothing by going first
        each(one, todo, workers, name)


class Behind:
    """Calls made on *workers* threads while the caller goes on, no more than
    *waiting* of them handed over and unfinished at once (each may hold a file's
    bytes).  Leaving the ``with`` waits for every one, and raises the first
    error unless the block is already raising its own."""

    def __init__(self, workers=3, waiting=None, name="write-behind"):
        from concurrent.futures import ThreadPoolExecutor
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
        self._room = threading.BoundedSemaphore(waiting or workers + 1)
        self._calls = []

    def run(self, fn, *args):
        """Hand over ``fn(*args)``; waits while too many are unfinished."""
        self._room.acquire()
        try:
            call = self._pool.submit(fn, *args)
        except BaseException:
            self._room.release()
            raise
        call.add_done_callback(lambda _c: self._room.release())
        self._calls.append(call)

    def __enter__(self):
        return self

    def __exit__(self, kind, _err, _tb):
        self._pool.shutdown(wait=True)
        if kind is None:
            for call in self._calls:
                call.result()
        return False
