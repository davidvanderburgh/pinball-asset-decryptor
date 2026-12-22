"""Server-side UI state and the event stream that mirrors it to the page.

:class:`EventBus` numbers every event and keeps the recent ones, so a page
that reconnects (or loads late) asks for "everything after N" and misses
nothing.  :class:`Store` is the UI state as plain JSON-able values, one
namespace per tab (``"extract"``, ``"audio"``, ``"shell"`` ...); a change is
published as a ``state`` event carrying only the keys that changed, and the
page keeps an identical copy.

Everything here is thread-safe: pipeline workers, HTTP handlers and the UI
loop all publish.
"""

import contextlib
import copy
import itertools
import json
import threading
import time
from collections import deque


def _jsonable(value):
    """Normalise a value to what json.dumps round-trips (tuples -> lists,
    sets -> sorted lists, non-str dict keys -> str)."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_jsonable(v) for v in value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _to_text(data):
    """An event as it goes over the wire; json.dumps answers in ASCII, so its
    length is its size in bytes."""
    return json.dumps(data, separators=(",", ":"))


# What the buffer may hold (PAD-2283).  Events a page has already been handed
# are only kept for a page that reconnects, and it can always reload the whole
# state instead, so little is enough.  Events no page has had yet are worth
# more: dropping one loses its dialog or its sound, not only its state.
KEEP_BYTES = 8 * 1024 * 1024
KEEP_BYTES_UNSENT = 64 * 1024 * 1024


class EventBus:
    """Numbered, buffered publish/subscribe for the page."""

    def __init__(self, keep=4000, keep_bytes=KEEP_BYTES,
                 keep_bytes_unsent=KEEP_BYTES_UNSENT):
        self._lock = threading.Condition()
        self._events = deque()               # (seq, json_text)
        self._keep = keep
        self._soft = keep_bytes
        self._hard = max(keep_bytes, keep_bytes_unsent)
        self._bytes = 0
        self._handed = 0                     # the newest event a page has had
        self._seq = itertools.count(1)
        self._last = 0
        self._closed = False

    @property
    def last_seq(self):
        return self._last

    @property
    def held_bytes(self):
        return self._bytes

    def publish(self, etype, **data):
        return self.publish_clean(etype, _jsonable(data))

    def publish_clean(self, etype, data):
        """:meth:`publish` for data that is plain JSON already (the store
        normalises what it keeps, and a 6,000-row list is slow to walk)."""
        text = _to_text(dict(data, t=etype))
        with self._lock:
            seq = next(self._seq)
            self._last = seq
            self._events.append((seq, text))
            self._bytes += len(text)
            self._trim()
            self._lock.notify_all()
        return seq

    def _trim(self):
        """Drop the oldest events over the limits, never the newest one.
        Only from the front: :meth:`since` counts on unbroken numbers."""
        events = self._events
        while len(events) > 1 and (
                len(events) > self._keep or self._bytes > self._hard
                or (self._bytes > self._soft
                    and events[0][0] <= self._handed)):
            self._bytes -= len(events.popleft()[1])

    def since(self, seq):
        """Events after ``seq`` as [(seq, text)], plus whether some were
        dropped (the page then reloads its whole state)."""
        with self._lock:
            if not self._events:
                return [], False
            first = self._events[0][0]
            gap = seq + 1 < first and seq < self._last
            # Sequence numbers are contiguous and increasing, so the events
            # after ``seq`` start at a known index: no walk of the whole
            # buffer under the lock on every SSE wake (PAD-797).
            start = max(0, seq + 1 - first)
            out = list(itertools.islice(self._events, start, None))
            self._handed = self._last
            self._trim()
            return out, gap

    def wait(self, seq, timeout):
        """Block until an event after ``seq`` exists (or timeout)."""
        deadline = time.monotonic() + timeout
        with self._lock:
            while self._last <= seq and not self._closed:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._lock.wait(left)
            return self._last > seq

    def close(self):
        with self._lock:
            self._closed = True
            self._lock.notify_all()

    @property
    def closed(self):
        return self._closed


_MISSING = object()
_SCALARS = (type(None), bool, int, float, str)


def _copy_value(value):
    """A caller's own copy of a stored value: a flat dict or list (every
    member a scalar) is copied shallowly, nested values deeply.  The footer
    and the toasts are read on every progress message, and a deep copy of
    a flat dict was most of that read (PAD-797)."""
    if isinstance(value, _SCALARS):
        return value
    if isinstance(value, dict):
        if all(isinstance(v, _SCALARS) for v in value.values()):
            return dict(value)
    elif isinstance(value, list):
        if all(isinstance(v, _SCALARS) for v in value):
            return list(value)
    return copy.deepcopy(value)


# A list this long that comes back with few rows changed is sent as those rows.
DIFF_MIN_ROWS = 64


def _changed_rows(old, new):
    """[[index, row], ...] when ``new`` is ``old`` with at most a quarter of
    its rows changed, else None (send the list itself)."""
    if not (isinstance(old, list) and isinstance(new, list)
            and len(old) == len(new) >= DIFF_MIN_ROWS):
        return None
    most = len(new) // 4
    rows = []
    for i, (a, b) in enumerate(zip(old, new)):
        if a != b:
            if len(rows) >= most or not isinstance(b, dict):
                return None
            rows.append([i, b])
    return rows


class Store:
    """The UI state, one dict per namespace, mirrored to the page.

    Every change is published while the store is still locked, so the page
    gets the changes in the order they were made here: an event that carries
    only some rows of a list is right only on top of the one before it."""

    def __init__(self, bus):
        self._bus = bus
        self._lock = threading.RLock()
        self._ns = {}
        self._held = {}         # (ns, key) -> {index: row}, open batches
        self._depth = {}        # (ns, key) -> how many batches are open

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._ns)

    def namespace(self, ns):
        with self._lock:
            return copy.deepcopy(self._ns.get(ns, {}))

    def get(self, ns, key, default=None):
        with self._lock:
            value = self._ns.get(ns, {}).get(key, _MISSING)
            if value is _MISSING:
                return default
            return _copy_value(value)

    def set(self, ns, **values):
        """Merge ``values`` into ``ns``; publish only the keys that changed,
        and of a long list with few rows changed only those rows."""
        values = {key: _jsonable(value) for key, value in values.items()}
        changed, patch, items = {}, {}, {}
        with self._lock:
            space = self._ns.setdefault(ns, {})
            for key, value in values.items():
                old = space.get(key, _MISSING)
                if old is _MISSING or old != value:
                    rows = _changed_rows(old, value)
                    if rows is None:
                        patch[key] = value
                    else:
                        items[key] = rows
                    space[key] = value
                    changed[key] = value
            if changed:
                self._send_held(ns)
                event = {"ns": ns, "patch": patch}
                if items:
                    event["items"] = items
                self._bus.publish_clean("state", event)
        return changed

    def replace(self, ns, values):
        """Replace the whole namespace (keys not in ``values`` are dropped)."""
        values = _jsonable(dict(values))
        with self._lock:
            self._send_held(ns)
            self._ns[ns] = values
            self._bus.publish_clean(
                "state", {"ns": ns, "patch": values, "replace": True})

    # -- rows of a list ----------------------------------------------------
    def set_items(self, ns, key, rows):
        """Replace the elements ``{index: value}`` of a list held at
        ``ns.key`` (table rows) without resending the whole list: one event
        however many there are.  True when any of them changed."""
        rows = {i: _jsonable(v) for i, v in rows.items()}
        with self._lock:
            return self._put_rows(ns, key, rows)

    def patch_items(self, ns, key, rows):
        """Merge the fields ``{index: {field: value}}`` into the dicts at
        ``ns.key[index]``, as one event."""
        rows = {i: _jsonable(v) for i, v in rows.items()}
        with self._lock:
            seq = self._ns.setdefault(ns, {}).get(key)
            if not isinstance(seq, list):
                return False
            return self._put_rows(ns, key, {
                i: {**seq[i], **fields} for i, fields in rows.items()
                if 0 <= i < len(seq) and isinstance(seq[i], dict)})

    def set_item(self, ns, key, index, value):
        """:meth:`set_items` for one row."""
        return self.set_items(ns, key, {index: value})

    def patch_item(self, ns, key, index, **fields):
        """:meth:`patch_items` for one row."""
        return self.patch_items(ns, key, {index: fields})

    @contextlib.contextmanager
    def batch(self, ns, key):
        """Row updates to the list at ``ns.key`` inside this block go out as
        one event at its end.  The store itself changes at once, and any
        other change to ``ns`` sends the rows held so far first."""
        at = (ns, key)
        with self._lock:
            self._depth[at] = self._depth.get(at, 0) + 1
        try:
            yield
        finally:
            with self._lock:
                self._depth[at] -= 1
                if not self._depth[at]:
                    del self._depth[at]
                    self._send_rows(ns, key, self._held.pop(at, None))

    def _put_rows(self, ns, key, rows):
        seq = self._ns.setdefault(ns, {}).get(key)
        if not isinstance(seq, list):
            return False
        changed = {i: v for i, v in rows.items()
                   if 0 <= i < len(seq) and seq[i] != v}
        if not changed:
            return False
        for i, v in changed.items():
            seq[i] = v
        if (ns, key) in self._depth:
            self._held.setdefault((ns, key), {}).update(changed)
        else:
            self._send_rows(ns, key, changed)
        return True

    def _send_held(self, ns):
        for at in [at for at in self._held if at[0] == ns]:
            self._send_rows(ns, at[1], self._held.pop(at))

    def _send_rows(self, ns, key, rows):
        if not rows:
            return
        if len(rows) == 1:
            (index, value), = rows.items()
            self._bus.publish_clean("item", {"ns": ns, "key": key,
                                             "index": index, "value": value})
        else:
            self._bus.publish_clean("items", {
                "ns": ns, "key": key, "rows": [[i, v] for i, v in rows.items()]})
