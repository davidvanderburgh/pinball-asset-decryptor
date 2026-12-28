"""The Pinball 2000 emulator rig, UI-free (PAD-2571): paths, command lines and
words for tools/p2k_emu, which runs Revenge From Mars and Star Wars Episode I
from the dumps of a machine's chips.  The tab itself is
``webui/tabs/emulate_pinball2000.py``.

The rig speaks the Chicago Gaming one's protocol, so what those share comes from
``emulate_cgc_core``.
"""

import json
import os
import pathlib
import re

from pinball_decryptor.webui import macbox, rig as _rig, wslg_windows
from ..core import rigslot, runtime
from ..plugins.pinball2000 import chips, machine
from .emulate_cgc_core import (  # noqa: F401 - the tab reads them here
    PHASES, POLL_FIRST_MS, POLL_IDLE_MS, POLL_MS, SETUP_BUSY, SETUP_LABEL,
    in_box, mem_text, parse_cache, playfield_script, setup_notice,
    state_text)

_TOOLS = pathlib.Path(__file__).resolve().parents[2] / "tools"
KINDS = ("p2k",)

#: watch.sh's exit code for "this is not a whole machine's chips"
NOT_THIS_RIG = 4
NOT_WHOLE = ("The emulator needs the whole machine's chips in one zip: U100 and "
             "U101 (the game), and U109 and U110 (the sounds). This file does "
             "not have them all.")
NO_FLASH = ("This game plays without sound: its zip has no copy of the sound "
            "board's 28F800 chip. Add the chip's 1 MB file to the zip to hear "
            "the game. The file ending in _sf.rom from a game update works "
            "too.")
#: watch.sh's exit codes that mean something a user can act on.
EXIT_TEXT = {
    3: "There is not enough free space in the app's Linux for this game (it "
       "needs about 200 MB). The Cache button lets you delete games unpacked "
       "earlier.",
    4: NOT_WHOLE,
    5: "The chips could not be unpacked. The file may be cut short or damaged: "
       "try copying it again.",
    6: "The game did not reach attract mode.",
    8: "The emulator could not be downloaded. Check that this computer is "
       "online, then press Start again.",
    macbox.UNSEEN: macbox.UNSEEN_TEXT,
}


def window_title(info):
    """The game's window as a pattern: QEMU names it after the game and the
    number of its screen, and may add a word when it holds the keyboard."""
    name = info.get("title_name") or ""
    return re.compile(r"^QEMU \(%s-\d+\)" % re.escape(name)) if name else wslg_windows.ANY


def platform_ok():
    """Windows, and a Mac in its container (``webui/macbox.py``, PAD-2592)."""
    return macbox.platform_ok()


def supported_names():
    return list(chips.GAMES.values())


def supported_file(path):
    """Does *path* hold the chips a Pinball 2000 machine starts from?"""
    return bool(path) and os.path.isfile(path) and machine.whole(path)


def title_of(path):
    if not supported_file(path):
        return ""
    return chips.GAMES.get(machine.named_game(path), "")


def kind_of(path):
    return "p2k" if supported_file(path) else ""


def kinds_to_try(path):
    kind = kind_of(path)
    return [kind] if kind else []


def refusal(path):
    """Why a file can't be played, for one the rig is not given."""
    return machine.cut_text(path) or NOT_WHOLE


def nearly(path):
    """Is *path* a machine's chips with some of them cut short?  The tab takes
    it over from Extract too, so that Start says what is wrong with it."""
    return bool(path) and os.path.isfile(path) and bool(machine.cut_text(path))


def note_for(_name):
    return ""


_flash_seen = {}


def flash_note(path, info=None):
    """The note for a machine without its sound flash: the running game's, by
    its status, else the picked file's.  The tab asks every few seconds, so a
    file is read once."""
    if (info or {}).get("running") == "1":
        return NO_FLASH if info.get("flash") == "0" else ""
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return ""
    key = (path, st.st_size, st.st_mtime_ns)
    if key not in _flash_seen:
        _flash_seen.clear()
        _flash_seen[key] = os.path.isfile(path) and machine.no_flash(path)
    return NO_FLASH if _flash_seen[key] else ""


def exit_text(rc):
    return EXIT_TEXT.get(rc, "")


def rig_dir(kind="p2k"):
    return os.environ.get("PAD_P2K_EMU_DIR") or str(_TOOLS / "p2k_emu")


_RIG_FILES = ("watch.sh", "stop.sh", "status.sh", "cancel.sh", "cache.sh",
              "ctl.sh", "prepare.sh", "run_game.sh", "killgame.sh",
              "p2kpath.sh", "encore.py", "chipset.py", "ballminder.py",
              "keys.json", "prebuilt/libslirp.so.0")


def rig_available(kind=None):
    """Present?  By file: a half-copied tools tree is what this catches."""
    return all(os.path.isfile(os.path.join(rig_dir(), *f.split("/")))
               for f in _RIG_FILES)


def can_run():
    return rig_available() and platform_ok()


def rig_distro():
    """The app's own Linux when it is installed, else the machine's
    default."""
    return runtime.distro_for("pinball2000")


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


def keys_for(title):
    """The keyboard keys of the game's window as the Keys card shows them:
    ``[{"title", "rows": [{"key", "does"}]}]``, *title*'s own keys last."""
    try:
        with open(os.path.join(rig_dir(), "keys.json"), encoding="utf-8") as f:
            table = json.load(f)
    except (OSError, ValueError):
        return []
    out = [{"title": "Any game", "rows": [
        {"key": key, "does": does} for key, does in table["common"]]}]
    for game, name in chips.GAMES.items():
        if name == title:
            out.append({"title": name, "rows": [
                {"key": key, "does": does}
                for key, _switch, does in table[game]["keys"]]})
    return out
