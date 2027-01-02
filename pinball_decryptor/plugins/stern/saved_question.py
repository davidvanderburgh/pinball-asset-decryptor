"""PAD-2829: "use saved progress?" at each player's first ball (PokeyCat, as Dungeons & Dragons and Venom ask).

A mode that keeps progress between games (:mod:`.saved_progress`) always carried on from it. With the tick on Play options
(the sidecar's ``saved_ask: {"on": true}``) every player with something saved is asked at the start of their game, with
the modes' own flipper menu (:mod:`.mode_menus`): YES plays on from it, NO plays one game from the start and leaves what is
saved alone. The rules are the mode runtime's (``pad_mode_runtime.c`` "USE IT OR NOT"); the question is a code mode of the
app's, ``sdk/saved_question.c``, put in the project as ``modes/saved_question`` by :func:`refresh` at every build while the
tick is on and another mode of the project keeps progress, and taken away when not.

The folder is the app's, not one of the owner's modes: :func:`.code_modes.code_slugs` leaves it out of every list, and the
builds add it back with :func:`build_entry`."""
import os
import shutil

from . import mode_project as MP

#: the project sidecar's key: ``{"on": true}``
STAGED_KEY = "saved_ask"
SLUG = "saved_question"
#: in the folder when it is the app's
MARK = "generated.txt"
MARK_TEXT = "Made by the app for \"Ask about saved progress\" on Play options (PAD-2829). Changes here are written over.\n"
#: the question's words until the runtime writes them, and the panel's colour and size
TITLE, COLOR, ROWS = "USE SAVED PROGRESS?", "#ffb000", 2
#: the Play options line under the tick
NOTE = "On the card: a player with saved progress has 15 seconds to answer. No answer means Yes."
NO_MODE = "No mode in this project saves progress now, so nobody is asked."
NO_SCREEN = "The app cannot put a question on this game's screen, so nobody is asked and saved progress is always used."


class SavedQuestionError(Exception):
    pass


def load(project):
    """Whether the project's sidecar asks for it."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: no
        return False
    return bool(isinstance(raw, dict) and raw.get("on"))


def save(project, on):
    """Ask (or stop asking) for it; returns what it was before."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    was = bool(isinstance(data.get(STAGED_KEY), dict) and data[STAGED_KEY].get("on"))
    if on:
        data[STAGED_KEY] = {"on": True}
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)
    return was


def folder(project):
    return MP.mode_folder(project, SLUG)


def is_ours(project):
    """True when ``modes/saved_question`` is the app's folder (it carries :data:`MARK`)."""
    return bool(project) and os.path.isfile(os.path.join(folder(project), MARK))


def wanted(project):
    """Whether the card gets the question: ticked, and a mode of the project keeps progress."""
    from . import saved_progress as SP
    return load(project) and SP.project_wants(project)


def source_file():
    from . import mode_runtime as MR
    return os.path.join(MR.sdk_dir(), SLUG + ".c")


def _put(path, text):
    try:
        with open(path, "r", encoding="utf-8") as f:
            if f.read() == text:
                return False
    except (OSError, UnicodeDecodeError):
        pass
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def refresh(project):
    """Bring ``modes/saved_question`` up to date with the tick: written when wanted (and changed), taken away when not.
    True when anything changed. Raises :class:`SavedQuestionError` when a mode of the owner's has that folder."""
    if not project:
        return False
    out = folder(project)
    if not wanted(project):
        if is_ours(project):
            shutil.rmtree(out, ignore_errors=True)
            return True
        return False
    if os.path.isdir(out) and os.listdir(out) and not is_ours(project):
        raise SavedQuestionError("Ask about saved progress needs the mode folder %s, and a mode of your own has it. "
                                 "Rename that mode, or untick the option on Play options." % SLUG)
    from . import block_modes as BM
    from . import code_modes as CM
    os.makedirs(out, exist_ok=True)
    changed = _put(os.path.join(out, MARK), MARK_TEXT)
    with open(source_file(), "r", encoding="utf-8") as f:
        changed = _put(os.path.join(out, SLUG + ".c"), f.read()) or changed
    BM._copy_kit(out)
    CM.save(project, SLUG, CM.CodeAssets(name="SAVED PROGRESS QUESTION", seconds=30, screen=False,
                                         menus=[{"title": TITLE, "color": COLOR, "rows": ROWS}]))
    return changed


def build_entry(project):
    """``[(slug, CodeAssets)]`` for a build's list of code modes: the question when it is in the project, else none."""
    from . import code_modes as CM
    return [(SLUG, CM.load(project, SLUG))] if is_ours(project) else []


def problem(project, prof):
    """Why a ticked project's card asks nobody, or ``""``."""
    from . import saved_progress as SP
    if not SP.project_wants(project):
        return NO_MODE
    return NO_SCREEN if prof is not None and not prof.can("screen") else ""
