"""PAD-2799: a Jersey Jack machine as a speaker for a phone's music (core/speaker.py; tools/jjp_emu/jjp_speaker.c).

The setting is the project's, as Stern's is. What the machine reads is ``speaker.cfg`` in the title's mode folder
(:func:`.custom_modes.title_dir`), which goes to the machine with the title's modes on an install ISO, a modes stick and a
Send; ``mkjjpmodes.folder_files`` adds the receivers and their script to it. The page and every Write bring the file in
line with the project (:func:`sync`). A folder that had the speaker once keeps the file, saying off: a Send takes nothing
off a machine."""
import os

from ...core import speaker as core
from ...core.speaker import CFG_NAME, OPTIONS

FIFO, STATE = "/run/pad-speaker.pcm", "/run/pad-speaker.state"
OFF_TEXT = "off\n"
#: the game's hook lists its runtime sees a game start and end by, as the score feed's
HOOKS = ("HookGameStart_", "HookBallStart_")
NO_TITLE = "Pick a Jersey Jack game's card first: the speaker goes on the machine with that game's modes."
NO_PORT = "The speaker does not work on %s: the app cannot see when its games end."
NOT_KNOWN = "The speaker is not in this build: the app does not know this version of the game."
HOW = 'While no game is on, phones on your Wi-Fi can play music through the machine. They list it as "%s"%s.'
HOW_BT = "; over Bluetooth too, when the machine has a Bluetooth adapter"


def _mk():
    from . import custom_modes as CM
    return CM


def title_refusal(label):
    """Why *label*'s game cannot be a speaker, or ``""``."""
    if not label:
        return NO_TITLE
    CM = _mk()
    port = CM.load_port(label)
    hooks = (port or {}).get("hooks") or {}
    # parity: Avatar's, Harry Potter's and Sonic's programs have no hook lists, so the runtime cannot tell a game is on
    if not port or not all(hooks.get(h) for h in HOOKS):
        return NO_PORT % CM.display_name(label, port)
    return ""


def title_name(label):
    """The game's plain name, without its version: what the phone lists when the owner gives no other."""
    import re
    if not label:
        return ""
    CM = _mk()
    return re.sub(r"\s+v?\d+(\.\d+)+.*$", "", CM.display_name(label, CM.load_port(label))).strip()


def cfg_text(name, opts=OPTIONS):
    """``speaker.cfg``. The Bluetooth of a Jersey Jack machine is the game's own, which its headphones use."""
    return ("# PAD-2799: the machine as a speaker while no game is on\n"
            "fifo %s\nstate %s\nname %s\n" % (FIFO, STATE, name)
            + ("bluetooth game\n" if opts["bluetooth"] else "") + ("screen\n" if opts["screen"] else ""))


def sync(label, project, log=None):
    """Bring *label*'s mode folder in line with *project*. True when the machine will be a speaker."""
    log = log or (lambda *a, **k: None)
    on, name = core.load(project)
    want = on and not core.name_problem(name)
    if not label:
        if want:
            log(NOT_KNOWN, "warning")
        return False
    why = title_refusal(label) if want else ""
    if why:
        log(why, "warning")
        want = False
    folder = _mk().title_dir(label, seed=want)
    path = os.path.join(folder, CFG_NAME) if folder else ""
    if want:
        shown, opts = core.shown_name(name, title_name(label)), core.options(project)
        core.payload("x86_64")                          # a damaged install is said now, not by the tool
        if opts["bluetooth"]:
            core.bt_payload("x86_64")
        _put(path, cfg_text(shown, opts))
        log(HOW % (shown, HOW_BT if opts["bluetooth"] else ""), "success")
    elif path and os.path.isfile(path):
        _put(path, OFF_TEXT)
    return want


def _put(path, text):
    data = text.encode("utf-8")
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
