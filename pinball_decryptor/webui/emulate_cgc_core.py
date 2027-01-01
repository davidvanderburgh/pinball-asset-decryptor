"""Emulate tab for Chicago Gaming - the page-free facts of its two rigs,
``tools/cgc_emu`` (Medieval Madness, Attack From Mars, Monster Bash, Cactus
Canyon) and ``tools/cgcpf_emu`` (Pulp Fiction).
The tab itself is ``webui/tabs/emulate_cgc.py``.

The machines are ARM boards, so the game's own program runs under qemu-arm,
which the app's own Linux carries, with a stand-in for the boards it drives
over SPI and GPIO.  See each rig's README.md.

TWO RIGS, ONE TAB (as Pinball Brothers').  The file's name, else the
game folder inside it, says which rig runs it; any other image is offered to each rig in turn,
and the rig looks inside it (``kinds_to_try``).
"""

import os
import pathlib
import re

from pinball_decryptor.core import rigslot, runtime
from pinball_decryptor.plugins.cgc import formats
from pinball_decryptor.webui import macbox, rig as _rig, wslg_windows
from ..core import wsl_up as _wsl_up

#: The rigs ship next to this package; the two variables move them (tests).
_TOOLS = pathlib.Path(__file__).resolve().parents[2] / "tools"
_DIRS = {"cgc": ("PAD_CGC_EMU_DIR", str(_TOOLS / "cgc_emu")),
         "cgcpf": ("PAD_CGCPF_EMU_DIR", str(_TOOLS / "cgcpf_emu"))}
#: the rigs behind the tab, in the order its Cache window reads them
KINDS = ("cgc", "cgcpf")

POLL_MS = 2000
POLL_IDLE_MS = 10000
POLL_FIRST_MS = 700

#: The games the emulator runs: (display name, the plugin's key, the rig).
SUPPORTED = (
    ("Medieval Madness", "mm_remake", "cgc"),
    ("Attack From Mars", "afm_remake", "cgc"),
    ("Monster Bash", "mb_remake", "cgc"),
    ("Cactus Canyon", "cactus_canyon", "cgc"),
    ("Pulp Fiction", "pulp_fiction", "cgcpf"),
)

#: What the rig calls each game (tools/cgc_emu/cgctitles.py), for the list of saves.
RIG_TITLES = {"mm": "Medieval Madness", "afm": "Attack From Mars",
              "mb": "Monster Bash", "cc": "Cactus Canyon"}

#: Shown on the page while this game is picked or running.
TITLE_NOTES = {
    "Pulp Fiction": (
        "Pulp Fiction's window shows the machine's service monitor (switches, "
        "lamps, coils and the score). It is the only screen the game draws."),
}

#: the footer's row while no start is on show (those have their own steps)
PHASES = ("Unpack", "Game", "Ready")

#: watch.sh's exit code for "this rig does not know the game in this image"
NOT_THIS_RIG = 4
#: watch.sh's exit codes that mean something a user can act on.
EXIT_TEXT = {
    3: "There is not enough free space in the app's Linux to unpack this game "
       "(Pulp Fiction needs about 4 GB, the others under 1 GB). The Cache "
       "button lets you delete games unpacked earlier.",
    4: "This file is not one of the Chicago Gaming games the emulator runs. "
       "Pick the installer or card image (.img) of Medieval Madness, Attack "
       "From Mars, Monster Bash, Cactus Canyon or Pulp Fiction.",
    5: "The game could not be unpacked. The image may be cut short or "
       "damaged: try downloading or copying it again.",
    6: "The game did not reach attract mode.",
    7: "The app's Linux on this PC can't run ARM games. Install the app's "
       "own Linux with Set up emulator, then press Start again.",
    8: "The modes could not be built, so the game was not started. The log "
       "above says what the compiler did not accept.",
    9: "These modes were made for a different game than this image. Pick the "
       "image of the game the modes are for, then press Try it again.",
    macbox.UNSEEN: macbox.UNSEEN_TEXT,
}

SETUP_LABEL = "Set up emulator…"
SETUP_BUSY = "Setting up…"


def supported_names():
    return [name for name, _key, _kind in SUPPORTED]


def _match(path):
    key = formats.detect_game(path or "")
    return next(((name, kind) for name, k, kind in SUPPORTED if k == key),
                ("", ""))


def supported_file(path):
    """Is *path* an image of one of the games the emulator runs?"""
    return bool(_match(path)[0])


def title_of(path):
    """The game an image is for, else ""."""
    return _match(path)[0]


def kind_of(path):
    """The rig that runs *path*: "cgc", "cgcpf" (Pulp Fiction),
    else ""."""
    return _match(path)[1]


def kinds_to_try(path):
    """The rigs to offer *path* to, in order: the one its name says, both for
    a disk image with another name (each looks inside and turns down what it
    doesn't know), none for anything else."""
    kind = kind_of(path)
    if kind:
        return [kind]
    return ["cgc", "cgcpf"] if formats.is_img_file(path or "") else []


def refusal(_path):
    """What the tab says about a file no rig is offered."""
    return EXIT_TEXT[NOT_THIS_RIG]


def note_for(name):
    """The page's note about a game, by its name or status.sh's title_name."""
    return TITLE_NOTES.get((name or "").replace(" (CGC)", ""), "")


def exit_text(rc):
    return EXIT_TEXT.get(rc, "")


def rig_dir(kind="cgc"):
    env, default = _DIRS[kind]
    return os.environ.get(env) or default


def playfield_script():
    """The switch window's program."""
    return os.path.join(rig_dir("cgc"), "cgcpf.py")


#: what each rig must have, by script
_RIG_FILES = {
    "cgc": ("watch.sh", "stop.sh", "status.sh", "cancel.sh", "cache.sh",
            "ctl.sh", "prepare.sh", "run_game.sh", "killgame.sh", "cgcpath.sh",
            "sound.sh", "cgcboard.py", "cgcswitches.py", "cgcview.py",
            "cgcpf.py", "cgctitles.py", "cgcshim.so", "buildmods.sh"),
    "cgcpf": ("watch.sh", "stop.sh", "status.sh", "cancel.sh", "cache.sh",
              "ctl.sh", "prepare.py", "run_game.sh", "killgame.sh",
              "cgcpfpath.sh", "pfball.py", "pfshim.so"),
}
#: what they borrow from the rigs beside them
_BORROWED = (("ap_emu", "appf.py"), ("rewind", "rigrewind.sh"), ("rewind", "rwlink.py"), ("pb_emu", "pbswitches.py"),
             ("pbio_emu", "pbioaudio.py"), ("jjp_emu", "jjpvol.py"))


def rig_available(kind=None):
    """Present?  Checked by script, not by directory - a half-copied tools
    tree is the failure this catches.  No *kind*: both rigs."""
    for k in ((kind,) if kind else tuple(_RIG_FILES)):
        d = rig_dir(k)
        if not all(os.path.isfile(os.path.join(d, s)) for s in _RIG_FILES[k]):
            return False
    tools = os.path.dirname(rig_dir("cgc"))
    return all(os.path.isfile(os.path.join(tools, *p)) for p in _BORROWED)


def window_title(info):
    """The game's window (cgcview.py --title) as a pattern.  The app names it
    after the picked file: the game without the maker its status adds, or the
    maker alone when the file's name says nothing."""
    name = info.get("title_name") or ""
    return wslg_windows.title_re(name, re.sub(r" \(CGC\)$", "", name), "Chicago Gaming",
                                 "Pedretti Gaming") if name else wslg_windows.ANY


def platform_ok():
    """watch.sh runs as root: in WSL, and in the Mac's container
    (``webui/macbox.py``, PAD-2501).  A function, not an inline test, so tests
    stub THIS rather than faking ``sys.platform``."""
    return macbox.platform_ok()


def in_box():
    """Does this machine run the rig in the container (macOS)?  Its own
    function for the same reason as :func:`platform_ok`."""
    return macbox.in_box()


def can_run():
    """The rig is here and this computer can run it: what the tab's Start
    needs."""
    return rig_available() and platform_ok()


def rig_distro():
    """The app's own Linux when it is installed, else the machine's
    default."""
    return runtime.distro_for("cgc")


def _rig_kw(kw):
    """The rig's folder, and *kw* for webui/rig.py: the distro, and the rig
    slot this app drives first in the env (``rigslot.rig_env``)."""
    d = rig_dir(kw.pop("kind", "cgc"))
    kw.setdefault("distro", rig_distro())
    kw["env"] = rigslot.rig_env() + list(kw.get("env") or ())
    return d, kw


def rig_cmd(*args, **kw):
    """A rig script's command line; ``kind="cgcpf"`` for Pulp Fiction's."""
    d, kw = _rig_kw(kw)
    if in_box():
        return macbox.box_cmd(d, *args, env=kw["env"])
    return _rig.rig_cmd(d, *args, **kw)


def rig_cmd_root(*args, **kw):
    """As root - in the Mac's container every script already is."""
    if in_box():
        return rig_cmd(*args, **kw)
    d, kw = _rig_kw(kw)
    return _rig.rig_cmd_root(d, *args, **kw)


def mem_text(kb):
    from .emulate_pb_core import mem_text as _text
    return _text(kb)


def state_text(info):
    """(label, hint) for the headline, first problem first."""
    if not info:
        return "Checking…", ""
    if info.get(_wsl_up.ASLEEP_KEY):
        return _wsl_up.ASLEEP_STATE
    if info.get("wsl") != "1":
        if in_box():
            return macbox.NO_DOCKER
        return ("WSL not answering",
                "The game runs inside WSL, the app's Linux.")
    if info.get("running") == "1":
        name = info.get("title_name") or "The game"
        if info.get("attract") != "1":
            return ("Starting", "%s is loading…" % name)
        if info.get("paused") == "1":
            return ("Paused", name)
        bits = [name]
        if mem_text(info.get("rss_kb")):
            bits.append(mem_text(info.get("rss_kb")))
        up = int(info.get("uptime_s") or 0)
        if up:
            bits.append("%d:%02d" % (up // 60, up % 60))
        return "Running", "  ·  ".join(bits)
    return "Stopped", ""


def setup_notice(info, rt_state, can_install=True):
    """``(text, button)`` for the tab's setup notice: what is not set up, and
    whether "Set up emulator…" can fix it.  ``("", False)`` when nothing is
    wrong (or nothing is known yet)."""
    if in_box():
        return "", False      # the first Start gets the container and all of it
    if rt_state == "foreign":
        from . import runtime_prompt
        return runtime_prompt.notice("foreign", ""), False
    if rt_state in ("absent", "stale") and can_install:
        what = ("is not on this PC yet" if rt_state == "absent"
                else "is from an older version of this app")
        return ("Not set up: the Linux this app installs for its emulators "
                "%s. Press “Set up emulator…” to install it (a one-time "
                "download)." % what, True)
    return "", False


def parse_cache(text):
    """``cache.sh --list`` -> ``(entries, disk)``: the AP rig's protocol."""
    from .emulate_ap_core import parse_cache as _parse
    return _parse(text)


def cache_label(entry):
    """What the Cache window calls an entry: the image it was unpacked from,
    MedievalMadness300Installer-c0dc3282 -> MedievalMadness300Installer.img."""
    name = entry["name"].split(":", 1)[-1]
    return entry.get("src") or re.sub(r"-[0-9a-f]{8}$", "", name)
