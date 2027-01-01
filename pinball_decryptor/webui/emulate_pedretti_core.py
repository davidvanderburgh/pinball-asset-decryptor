"""The Pedretti Gaming emulator rig, UI-free (PAD-2510): paths, command lines
and words for tools/pedretti_emu, which runs Tales of the Arabian Nights from
its update zip.  The tab itself is ``webui/tabs/emulate_pedretti.py``.

The rig is built on the Chicago Gaming one (tools/cgc_emu: its board, windows
and sound), so what those share comes from ``emulate_cgc_core``.
"""

import os
import pathlib
import re

from pinball_decryptor.webui import rig as _rig
from . import macbox
from ..core import rigslot, runtime
from ..plugins.pedretti import formats
from . import emulate_cgc_core as _cgc
from .emulate_project import PROJECT_EXIT, PROJECT_EXIT_TEXT
from .emulate_cgc_core import (  # noqa: F401 - the tab reads them here
    PHASES, POLL_FIRST_MS, POLL_IDLE_MS, POLL_MS, SETUP_BUSY, SETUP_LABEL,
    in_box, mem_text, parse_cache, playfield_script, setup_notice,
    state_text, window_title)

_TOOLS = pathlib.Path(__file__).resolve().parents[2] / "tools"
KINDS = ("pedretti",)
TITLE = "Tales of the Arabian Nights"

#: watch.sh's exit code for "this is not a version the rig knows"
NOT_THIS_RIG = 4
FUNHOUSE = ("Funhouse 2.0 can't be played in the emulator. Its program needs "
            "the PinSound board's own Linux, which is not in its updates.")
#: watch.sh's exit codes that mean something a user can act on.
EXIT_TEXT = {
    PROJECT_EXIT: PROJECT_EXIT_TEXT,
    3: "There is not enough free space in the app's Linux to unpack this game "
       "(it needs about 500 MB). The Cache button lets you delete games "
       "unpacked earlier.",
    4: "The emulator does not know the version of the game in this file. It "
       "runs Tales of the Arabian Nights 0.992: pick that update (.zip), or "
       "one this app wrote from it.",
    5: "The game could not be unpacked. The file may be cut short or damaged: "
       "try downloading or copying it again.",
    6: "The game did not reach attract mode.",
    7: "The app's Linux can't run ARM games. Install the app's own "
       "Linux with Set up emulator, then press Start again.",
    9: "These modes were made for a different version of the game than this "
       "update. Pick the update your project came from, then press Try it "
       "again.",
    macbox.UNSEEN: macbox.UNSEEN_TEXT,
}


def platform_ok():
    """Windows, and a Mac in its container (``webui/macbox.py``, PAD-2592)."""
    return macbox.platform_ok()


def supported_names():
    return [TITLE]


def supported_file(path):
    """Is *path* an update of the game the emulator runs?"""
    return bool(path) and formats.is_totan_update(path)


def title_of(path):
    return TITLE if supported_file(path) else ""


def kind_of(path):
    return "pedretti" if supported_file(path) else ""


def kinds_to_try(path):
    kind = kind_of(path)
    return [kind] if kind else []


def refusal(path):
    """Why *path* can't be played, for a file the rig is not given."""
    if formats.is_code_update(path):
        return FUNHOUSE
    return ("This is not an update of Tales of the Arabian Nights. Pick the "
            "game's update file (.zip).")


def note_for(_name):
    return ""


def exit_text(rc):
    return EXIT_TEXT.get(rc, "")


def rig_dir(kind="pedretti"):
    return os.environ.get("PAD_PEDRETTI_EMU_DIR") or str(_TOOLS / "pedretti_emu")


_RIG_FILES = ("watch.sh", "stop.sh", "status.sh", "cancel.sh", "cache.sh",
              "ctl.sh", "prepare.sh", "run_game.sh", "killgame.sh",
              "pedpath.sh", "jail.py", "totan.py", "prebuilt/totan_shim.so",
              "prebuilt/sys/libc.so.6", "modes/mkpedmodes.py")


def rig_available(kind=None):
    """Present?  By file: a half-copied tools tree is what this catches."""
    return (all(os.path.isfile(os.path.join(rig_dir(), *f.split("/")))
                for f in _RIG_FILES)
            and _cgc.rig_available("cgc"))


def can_run():
    return rig_available() and platform_ok()


def rig_distro():
    """The app's own Linux when it is installed, else the machine's
    default."""
    return runtime.distro_for("pedretti")


def _rig_kw(kw):
    kw.pop("kind", None)
    kw.setdefault("distro", rig_distro())
    kw["env"] = rigslot.rig_env() + list(kw.get("env") or ())
    return kw


def rig_cmd(*args, **kw):
    kw = _rig_kw(kw)
    if in_box():
        return macbox.box_cmd(rig_dir(), *args, env=kw["env"])
    return _rig.rig_cmd(rig_dir(), *args, **kw)


def rig_cmd_root(*args, **kw):
    if in_box():
        return rig_cmd(*args, **kw)
    return _rig.rig_cmd_root(rig_dir(), *args, **_rig_kw(kw))


def cache_label(entry):
    """What the Cache window calls an entry: the file it was unpacked from."""
    return entry.get("src") or re.sub(r"-[0-9a-f]{8}$", "", entry["name"])
