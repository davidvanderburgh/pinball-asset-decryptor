"""PAD-2714: a Stern Spike 2 or Spike 3 machine (PAD-2799) as a speaker (core/speaker.py; pad_mode_runtime.c "the machine as a speaker").

The card gets ``speaker.cfg``, the two receivers (AirPlay; DLNA, PAD-2802) and their script beside the mode runtime, and the
Bluetooth one with its adapters' driver where the project asks for it. The runtime starts the script
with the game, mixes the music into the game's own two sound cards while no game is on, and hands the game's sound on
untouched while one is. A Spike 3 game has one sound card, and its own Bluetooth runs all the time: ``bluetooth game``
says so to the script. It changes no score: a card with nothing else on it stays on Insider Connected."""
import os

from ...core import speaker as core
from ...core.speaker import CFG_NAME, RECEIVER_NAMES, SCRIPT_NAME, SpeakerError  # noqa: F401 - the card writer's names

FIFO, STATE = "/run/pad-speaker.pcm", "/run/pad-speaker.state"
NO_TITLE = "The app cannot tell which game this project is for."
NO_PORT = "The app does not know %s well enough to see when a game is being played."
HOW = 'while no game is on, phones on your Wi-Fi can play music through the machine. They list it as "%s"'

HOW_BT = "; with a USB Bluetooth adapter in the machine, over Bluetooth too"


def how(name, project):
    """What the card does, in the log's words."""
    return HOW % name + (HOW_BT if core.options(project)["bluetooth"] else "")


def port_ok(port):
    """Whether a parsed port says when a game is on (pad_mode_runtime.c mspk_arm)."""
    return bool(port) and "mode_mask" in port.get("data", {})


def title_refusal(prof):
    """Why ``prof``'s game cannot be a speaker, or ``""``."""
    if prof is None:
        return NO_TITLE
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return NO_PORT % prof.label
    return "" if port_ok(port) else NO_PORT % prof.label


def title_name(prof):
    """The game's plain name: a profile's label less its version ("Godzilla Premium/LE 1.17": "Godzilla")."""
    import re
    label = getattr(prof, "label", "") or ""
    label = re.sub(r"\s+v?\d+(\.\d+)+.*$", "", label)
    return re.sub(r"\s+\(?(Premium/LE|Premium|LE|Pro)\)?$", "", label).strip()


def card_name(project, prof):
    """The name the phone lists for *project*'s card."""
    return core.shown_name(core.load(project)[1], title_name(prof))


def cpu_of(game_elf):
    """The machine's CPU as the receivers are named, by its game program."""
    from .adjustments import is_wide
    return "aarch64" if game_elf and is_wide(bytes(game_elf[:0x40])) else "armv7"


def cfg_text(name, game_elf, only, opts=core.OPTIONS):
    """``speaker.cfg``; *opts* as core/speaker.py's; *only* when the card carries nothing else of the runtime's."""
    from .handicap import start_button
    try:
        start = start_button(game_elf) if game_elf else None
    except Exception:                                   # noqa: BLE001 - a build the reader cannot read: the player count tells
        start = None
    return ("# PAD-2714: the machine as a speaker while no game is on\n"
            "fifo %s\nstate %s\nname %s\n" % (FIFO, STATE, name)
            + (("bluetooth game\n" if cpu_of(game_elf) == "aarch64" else "bluetooth\n") if opts["bluetooth"] else "") + ("screen\n" if opts["screen"] else "")
            + ("start %d\n" % start if start else "") + ("only\n" if only else ""))


def write_files(folder, name, game_elf, only, opts=core.OPTIONS):
    """The speaker's files for a card, put in *folder*; their paths, ``speaker.cfg`` first."""
    cpu = cpu_of(game_elf)
    files = {CFG_NAME: cfg_text(name, game_elf, only, opts).encode("utf-8")}
    files.update(core.payload(cpu))
    if opts["bluetooth"]:
        files.update(core.bt_payload(cpu))
    os.makedirs(folder, exist_ok=True)
    out = []
    for n, body in files.items():
        out.append(os.path.join(folder, n))
        with open(out[-1], "wb") as f:
            f.write(body)
    return out
