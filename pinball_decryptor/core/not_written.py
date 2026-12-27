"""The files a build could not put on the card (PAD-2594).

A build whose whole-file copies fail still finishes: everything else is on the
card, and the files that did not make it keep what the card had.  Only the log
said so, and the box at the end said the Write was complete.  The copier notes
those files here and that box names them.
"""

import os
import tempfile
import threading

_lock = threading.Lock()
_files = {}                     # card path -> (name to show, why)


def _shown(card_path, src):
    """The user's own name for it: a clip is a numbered file on the card
    ("scene.assets/35.asset/28.asset") and WeAreTheXilien.mp4 in the project.
    A file the build made itself (in the temp folder, or a dot folder such as
    .write_cache) has no name they would know, so its place on the card."""
    name = os.path.basename(str(src))
    src = os.path.normcase(os.path.abspath(str(src)))
    temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    if src.startswith(temp + os.sep) or any(
            part.startswith(".") for part in src.split(os.sep)):
        return str(card_path)
    return name


def note(jobs, why):
    """*jobs*: ``(card path, the file that was to go there)`` pairs."""
    with _lock:
        for card_path, src in jobs:
            _files[str(card_path)] = (_shown(card_path, src), str(why))


def forget(files=None):
    """The card paths *files* are about to be tried again (None: a new run starts)."""
    with _lock:
        if files is None:
            _files.clear()
        for f in files or ():
            _files.pop(str(f), None)


def take():
    """``(names, [each reason once])``, and the list is empty again."""
    with _lock:
        files = [name for name, _why in _files.values()]
        whys = list(dict.fromkeys(why for _name, why in _files.values()))
        _files.clear()
    return files, whys


def text(files, whys, most=10):
    """What the end box says about them."""
    lines = ["  • %s" % f for f in files[:most]]
    if len(files) > most:
        lines.append("  • ... and %d more" % (len(files) - most))
    return ("⚠ %d file(s) could NOT be put on the card, so it still has the "
            "old ones:\n\n%s\n\n%s\n\nFix that and run the Write again before "
            "you use this card." % (len(files), "\n".join(lines),
                                    "\n\n".join(whys)))
