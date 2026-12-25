"""The list of builds that run one after another (PAD-2291): what is in it, what became of each, and what an unattended
build answers when it is asked something.  No windows here; ``pinball_decryptor/unattended.py`` runs it.

A row holds what the user chose when they added it (the original, where the build goes, its name, the Write tab's
options).  The project's replacements are read when its turn comes.  The list is kept in a file beside settings.json, so
it is still there after a restart; a build that was running then waits again, and nothing starts by itself.
"""

import json
import logging
import os
import time
import uuid

from .atomic_file import write_json_atomic

log = logging.getLogger(__name__)

FILE_NAME = "build_queue.json"

WAITING, BUILDING, DONE, FAILED, NEEDS_YOU, CANCELED = (
    "waiting", "building", "done", "failed", "needs you", "canceled")
ENDED = (DONE, FAILED, NEEDS_YOU, CANCELED)

#: Questions with an answer that loses nothing.  Anything else a build asks is left for the user.
UPDATE_TITLE = "Update the last build?"                 # yes: only what changed is written
EXISTS_TITLE = "File Exists"                            # yes only when agreed to as the build was added
SAFE_ANSWERS = {
    UPDATE_TITLE: "yes",
    "Save the update as a new file?": "no",             # a whole build from the original
    "Build the new file from the original?": "ok",
    # the tabs still list the project that was open before; the build reads the queued one's own picks
    "Replacements from another folder": "yes",
}
#: Offers a refused build makes.  Not taken, and not a question to come back to: the row says why it failed.
REFUSED_OFFERS = ("SD card size",)


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a or "")) == os.path.normcase(os.path.abspath(b or ""))


class Answers:
    """Answers a build's questions while nobody is there.  ``agreed``: titles the user has said yes to."""

    def __init__(self, agreed=()):
        self.agreed = set(agreed)
        self.said = []                                  # (title, text) of messages with one button
        self.asked = None                               # (title, text) of the question left for the user
        self.can_agree = False                          # a later "yes" to that question lets the build go on
        self.offers = []

    def __call__(self, title, message, buttons, default=None):
        title, message = str(title or ""), str(message or "")
        ids = [b["id"] for b in buttons]
        if len(ids) == 1:
            self.said.append((title, message))
            return ids[0]
        want = SAFE_ANSWERS.get(title)
        if title in self.agreed:
            want = next((i for i in ("yes", "ok") if i in ids), None)
        if want in ids:
            return want
        if title in REFUSED_OFFERS:
            self.offers.append(message)
        else:
            self.asked = (title, message)
            self.can_agree = len(ids) == 2 and bool({"yes", "ok"} & set(ids))
        return next((i for i in ("cancel", "no") if i in ids), ids[-1])


class BuildQueue:
    def __init__(self, path=None, save=True):
        self.path, self._save, self.rows = path, bool(save and path), []
        if path:
            self._load()

    # the file ---------------------------------------------------------------
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                rows = json.load(fh).get("rows")
        except (OSError, ValueError, AttributeError):
            return
        for row in rows if isinstance(rows, list) else ():
            if not (isinstance(row, dict) and isinstance(row.get("folder"), str) and row["folder"]):
                continue
            row = {**self._blank(), **row}
            if row["state"] == BUILDING or row["state"] not in ENDED:
                row.update(state=WAITING, started=None)
            self.rows.append(row)

    def save(self):
        if not self._save:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            write_json_atomic(self.path, {"rows": self.rows})
        except OSError:
            log.warning("the build queue could not be saved", exc_info=True)

    # the rows ---------------------------------------------------------------
    @staticmethod
    def _blank():
        return {"id": uuid.uuid4().hex[:12], "folder": "", "name": "", "mfr": "", "original": "", "output_dir": "",
                "filename": "", "options": {}, "agreed": [], "state": WAITING, "note": "", "question": "",
                "output": "", "started": None, "finished": None}

    def get(self, row_id):
        return next((r for r in self.rows if r["id"] == row_id), None)

    def add(self, **fields):
        row = {**self._blank(), **fields}
        self.rows.append(row)
        self.save()
        return row

    def update(self, row, **fields):
        row.update(fields)
        self.save()

    def remove(self, row_id):
        row = self.get(row_id)
        if row is None or row["state"] == BUILDING:
            return False
        self.rows.remove(row)
        self.save()
        return True

    def move(self, row_id, step):
        """Swap a waiting row with the next waiting one above (-1) or below (1)."""
        row = self.get(row_id)
        if row is None or row["state"] != WAITING:
            return False
        at = self.rows.index(row)
        to = at + step
        while 0 <= to < len(self.rows) and self.rows[to]["state"] != WAITING:
            to += step
        if not 0 <= to < len(self.rows):
            return False
        self.rows[at], self.rows[to] = self.rows[to], self.rows[at]
        self.save()
        return True

    def place(self, row_id, by_id, after=False):
        """Put a waiting row right before (or *after*) another waiting one: a drag (PAD-2352)."""
        row, by = self.get(row_id), self.get(by_id)
        if row is None or by is None or row is by or row["state"] != WAITING or by["state"] != WAITING:
            return False
        self.rows.remove(row)
        self.rows.insert(self.rows.index(by) + (1 if after else 0), row)
        self.save()
        return True

    def again(self, row_id, agree=False):
        """Put an ended row back to waiting; *agree*: with yes to the question it stopped at."""
        row = self.get(row_id)
        if row is None or row["state"] not in ENDED:
            return False
        agreed = list(row["agreed"])
        if agree and row["question"] and row["question"] not in agreed:
            agreed.append(row["question"])
        self.update(row, state=WAITING, note="", question="", started=None, finished=None, agreed=agreed)
        return True

    def clear_ended(self):
        self.rows = [r for r in self.rows if r["state"] not in ENDED]
        self.save()

    def waiting(self):
        return [r for r in self.rows if r["state"] == WAITING]

    def clash(self, folder, output):
        """The row that has not run yet and builds the same file, or None (no name yet: the same project)."""
        return next((r for r in self.rows if r["state"] in (WAITING, BUILDING) and (
            same_path(r["output"], output) if r["output"] and output else same_path(r["folder"], folder))), None)

    def begin(self, row):
        self.update(row, state=BUILDING, note="", question="", started=time.time(), finished=None)

    def end(self, row, state, note="", question=""):
        self.update(row, state=state, note=note, question=question, finished=time.time())
