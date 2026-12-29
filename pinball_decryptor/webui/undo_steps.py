"""PAD-2618: Undo / Redo for a tab's list, one engine for Video, Images, Text and Audio.

A step keeps only what a change moved, entry by entry, as it was and as it became, so Undo puts back just that and Redo
does it again. The steps are kept per project folder and go with it. After an Undo or a Redo the page is told which rows it
changed: it scrolls to them and marks them (``static/js/core/undomark.js``).

Store keys (in the tab's own namespace):
  undo       {undo, redo}: what the next Undo / Redo would take back or do again ("" for nothing)
  undo_mark  {seq, keys, redo}: the rows (and boxes) the last one changed; seq goes up with each
"""

import contextlib
import copy
import os
import time

from .rpc import rpc

#: steps kept per project folder
UNDO_STEPS = 100
#: a slider still moving goes on being the same step this long after its last move (seconds)
SAME_MOVE_S = 1.2

#: an entry a part did not have
NONE = object()


def moved_entries(before, after):
    """``{part: {key: (was, now)}}`` between two ``{part: {key: value}}``; a missing entry is :data:`NONE`."""
    out = {}
    for part, now in after.items():
        was = before.get(part) or {}
        if was == now:
            continue
        moved = {k: (was.get(k, NONE), now.get(k, NONE)) for k in set(was) | set(now)
                 if was.get(k, NONE) != now.get(k, NONE)}
        if moved:
            out[part] = moved
    return out


def put_entries(have, moved, side, takes=None):
    """Give each entry of *moved* its value from *side* in the dict or set *have*. *takes(key)* False: the entry is
    taken out all right but not put in (its row is gone)."""
    is_set = isinstance(have, set)
    for key, pair in moved.items():
        value = pair[side]
        if value is NONE:
            have.discard(key) if is_set else have.pop(key, None)
        elif takes is None or takes(key):
            if isinstance(value, (dict, list, set)):
                value = copy.deepcopy(value)        # the tab edits its own in place
            have.add(key) if is_set else have.__setitem__(key, value)


class UndoSteps:
    """The stacks, the buttons' words and the mark. A tab gives ``_u_put(step, side)`` (side 0 as it was, 1 as it became;
    returns the rows whose original file it put back) and ``_u_keys(step)`` (what to mark, made visible first)."""

    #: how the log names the tab
    _u_label = "Replace"

    def _u_init(self):
        self._u_busy = False
        self._u_before = None
        self._u_undo = []
        self._u_redo = []
        self._u_seq = 0
        self.set(undo={"undo": "", "redo": ""}, undo_mark={"seq": 0, "keys": [], "redo": False})

    def _u_reset(self):
        self._u_undo, self._u_redo = [], []
        self._u_publish()

    def _u_publish(self):
        self.set(undo={"undo": self._u_undo[-1]["what"] if self._u_undo else "",
                       "redo": self._u_redo[-1]["what"] if self._u_redo else ""})

    def _u_push(self, step):
        self._u_undo.append(step)
        del self._u_undo[:-UNDO_STEPS]
        self._u_redo = []
        self._u_publish()

    def _u_blocked(self):
        return self._is_running()

    @rpc
    def undo(self, redo=False):
        """Undo (or Redo) the last change on the tab (Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z)."""
        if self._u_busy or self._u_blocked():
            return False
        src, dst = (self._u_redo, self._u_undo) if redo else (self._u_undo, self._u_redo)
        if not src:
            return False
        step = src.pop()
        self._u_busy = True
        try:
            back = self._u_put(step, 1 if redo else 0) or []
            keys = self._u_keys(step)
        finally:
            self._u_busy = False
        dst.append(step)
        self.log("%s: %s %s%s." % (
            self._u_label, "redid" if redo else "undid", step["what"],
            (" (%s the card's original file back in the project folder)"
             % ("its slot has" if len(back) == 1 else "%d slots have" % len(back)))
            if back else ""), "info")
        self._u_publish()
        self._u_seq += 1
        self.set(undo_mark={"seq": self._u_seq, "keys": list(keys), "redo": bool(redo)})
        return True


class SavedSteps(UndoSteps):
    """A tab whose every change ends in its save: the save compares what the tab holds with what it held at the save
    before, and the difference is a step. A tab gives ``_u_picks()`` (``{part: {key: value}}``) and ``_u_name(moved)``;
    it calls ``_u_saved()`` from its save, and ``_u_saw()`` where it takes something in that is no change of the
    user's (a scan, a change with an Undo of its own)."""

    #: the parts a slider moves: a run of moves of one is one step
    _u_sliders = ()

    def _u_applied(self, rels):
        """Those of *rels* whose file in the project folder is a build's and not the card's own."""
        return []

    def _u_bare(self, step, side):
        """The rows a step leaves without a pick: they get the card's original file back, as Clear gives it. A row that
        held a build's file and no pick before the step is left as it was."""
        picks = step["slots"].get("assign") or {}
        gone = step["slots"].get("missing") or {}
        built = () if side else step.get("built", ())
        return [rel for rel, pair in picks.items() if pair[side] is NONE and rel not in built
                and (rel not in gone or gone[rel][side] is NONE)]

    def _u_init(self):
        super()._u_init()
        self._u_last = None
        self._u_moved_at = 0.0

    def _u_reset(self):
        super()._u_reset()
        self._u_saw()

    def _u_saw(self):
        self._u_last = self._u_picks()

    @contextlib.contextmanager
    def _u_quiet(self):
        """What is changed inside is no step."""
        busy, self._u_busy = self._u_busy, True
        try:
            yield
        finally:
            self._u_busy = busy
            if not busy:
                self._u_saw()

    def _u_saved(self):
        now = self._u_picks()
        before, self._u_last = self._u_last, now
        if self._u_busy or before is None:
            return
        moved = moved_entries(before, now)
        if not moved:
            return
        t = time.monotonic()
        last = self._u_undo[-1] if self._u_undo else None
        still_moving = (last is not None and not self._u_redo and t - self._u_moved_at < SAME_MOVE_S
                        and set(moved) <= set(self._u_sliders)
                        and {p: set(m) for p, m in moved.items()} == {p: set(m) for p, m in last["slots"].items()})
        self._u_moved_at = t
        if still_moving:
            last["slots"] = {p: {k: (last["slots"][p][k][0], pair[1]) for k, pair in m.items()} for p, m in moved.items()}
            return
        new = [rel for rel, pair in (moved.get("assign") or {}).items() if pair[0] is NONE]
        self._u_push({"what": self._u_name(moved), "slots": moved, "boxes": {},
                      "built": set(self._u_applied(new)) if new else set()})

    @rpc
    def undo(self, redo=False):
        try:
            return super().undo(redo)
        finally:
            self._u_moved_at = 0.0
            self._u_saw()


def names_of(keys, one, many):
    """"clearing %s" with the file's name for one row, "clearing %d replacements" for several."""
    keys = list(keys)
    return one % os.path.basename(str(keys[0])) if len(keys) == 1 else many % len(keys)


def pick_words(moved, part="assign"):
    """How a step that picked or cleared replacements is called, or None when it did neither."""
    picks = moved.get(part)
    if not picks:
        return None
    if all(now is NONE for _was, now in picks.values()):
        return names_of(picks, "clearing %s", "clearing %d replacements")
    return names_of(picks, "the pick for %s", "the picks for %d files")
