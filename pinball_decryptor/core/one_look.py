"""One look at the project's files for one answer (PAD-2581).

A tab's refresh asks the same thing over and over (which card is this project's, which ports are there), and each
answer lists folders and reads files again so that a change is always seen. For Play options that was 2,200 times
over in one refresh, 7 seconds the whole app stood still. Inside :func:`one_look` each is worked out once::

    with one_look():
        ...                                     # once("ports", work) runs work() the first time only

The next look asks everything again, so nothing here ever goes out of date by more than one refresh. Keep a look to
code that only reads and hold none across a ``yield`` (other work would run inside it). What changes the files in the
middle of one calls :func:`look_again`."""

import contextlib
import threading

_HERE = threading.local()                       # another thread's look is its own


@contextlib.contextmanager
def one_look():
    """While this is open, :func:`once` answers this thread from what it already worked out. One inside another is
    part of the outer one."""
    if getattr(_HERE, "got", None) is not None:
        yield
        return
    _HERE.got = {}
    try:
        yield
    finally:
        _HERE.got = None


def once(key, work):
    """``work()``, or what it gave for *key* earlier in this look. The answer is shared: a caller that hands it on to be
    changed copies it. Outside a look it is always worked out; one that raises is not kept."""
    got = getattr(_HERE, "got", None)
    if got is None:
        return work()
    if key not in got:
        out = work()
        got[key] = out
        return out
    return got[key]


def look_again():
    """Forget what this look worked out: the files were just changed."""
    got = getattr(_HERE, "got", None)
    if got:
        got.clear()
