"""The "PAD is using a lot of disk space" warning.

DragonRR (2026-12-05): "when PAD is using 50Gb or more then it should pop up a
warning which the user can dismiss or take them to manage disk space. In the
settings panel - let the user turn this warning off. If the user dismisses
the warning, warn them again in 50gb steps. In the settings panel - let the
user choose the warning steps via a text input box 3 characters max in GB".

What counts as PAD's: the virtual disk files :func:`disk_giveback.disks`
lists (the app's Linux, the rigs' data disk, the card store, the card cache,
a previous Linux it still owes space in) and what it left in Windows' temp
folder.  A virtual disk never shrinks by itself, so this is the space the
drive has really lost to PAD.

The choice lives in its own small file beside the space keeper's (the keeper
rewrites its own whole state from worker threads)."""

import json
import logging
import os

log = logging.getLogger(__name__)

#: a GiB (1024**3 bytes; Windows Explorer shows the same amount as "GB")
GB = 1024 ** 3
DEFAULT_STEP_GB = 50
#: the step box takes 3 digits
MAX_STEP_GB = 999


def state_path():
    override = os.environ.get("PAD_DISK_WARNING_STATE")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "pinball_decryptor", "disk_warning.json")


def load():
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(st):
    p = state_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, p)
    except OSError:
        log.exception("saving %s", p)


def enabled(st=None):
    """On unless the user turned it off."""
    st = load() if st is None else st
    return st.get("on", True) is not False


def set_enabled(on):
    st = load()
    st["on"] = bool(on)
    _save(st)


def parse_step(text):
    """The step box's text as whole GB (1-999), or None when it is not."""
    s = str(text if text is not None else "").strip()
    if not s.isdigit() or len(s) > 3:
        return None
    n = int(s)
    return n if 1 <= n <= MAX_STEP_GB else None


def step_gb(st=None):
    st = load() if st is None else st
    n = parse_step(st.get("step"))
    return n or DEFAULT_STEP_GB


def set_step(text):
    """Save the step box; the new step's warnings count from scratch (a
    dismissal at the old step's level no longer applies).  Returns the step
    kept, or None when the text is not 1-999."""
    n = parse_step(text)
    if n is None:
        return None
    st = load()
    if st.get("step") != n:
        st["step"] = n
        st.pop("dismissed", None)
        _save(st)
    return n


def level(total_bytes, step):
    """The warning level reached: the highest whole step at or under the
    total, in GB (0 under the first step)."""
    if step <= 0:
        return 0
    return int(total_bytes // (step * GB)) * step


def due(total_bytes, st=None):
    """The level to warn about now, or 0: on, at least one step used, and
    above the level last dismissed.  Going back under that level (after a
    clean-up) lets the warning come again when it is passed once more."""
    st = load() if st is None else st
    if not enabled(st):
        return 0
    lvl = level(total_bytes, step_gb(st))
    if lvl <= 0:
        return 0
    try:
        seen = int(st.get("dismissed") or 0)
    except (TypeError, ValueError):
        seen = 0
    return lvl if lvl > seen else 0


def dismiss(lvl):
    """The user answered the warning at ``lvl`` GB: the next one waits for
    the next step."""
    st = load()
    st["dismissed"] = int(lvl)
    _save(st)


def settle(total_bytes):
    """Space was given back: forget a dismissal above the level now
    reached, so passing it again warns again."""
    st = load()
    try:
        seen = int(st.get("dismissed") or 0)
    except (TypeError, ValueError):
        return
    now = level(total_bytes, step_gb(st))
    if seen > now:
        if now:
            st["dismissed"] = now
        else:
            st.pop("dismissed", None)
        _save(st)


def gb_text(n_bytes):
    """Whole GiB: "63 GiB"."""
    return "%d GiB" % int(round(n_bytes / GB))


def used_bytes(temp_bytes=0):
    """What PAD has taken on this PC's drives: its virtual disk files plus
    ``temp_bytes`` (Windows temp, counted by the caller's scan)."""
    total = int(temp_bytes or 0)
    try:
        from . import disk_giveback
        for d in disk_giveback.disks():
            total += int(d.get("size") or 0)
    except Exception:                                   # noqa: BLE001
        log.exception("measuring the app's disks")
    return total
