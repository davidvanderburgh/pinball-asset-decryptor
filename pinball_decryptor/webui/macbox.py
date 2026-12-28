"""The American Pinball, Barrels of Fun, Chicago Gaming, Dutch Pinball,
Pinball Brothers (PAD-2501), Pedretti, Pinball 2000 and Stern Spike 1
(PAD-2592) emulators on a Mac.

On Windows these rigs run in the app's own Linux.  A Mac runs the same
scripts in a Linux container, through ``tools/rigbox/rigbox.sh <rig> <script>
...``: one container per maker, removed by Stop.  The game and its virtual
playfield are windows on the container's screen, which macOS Screen Sharing
shows.  Stern's and Spooky's containers are older and have scripts of their
own (padbox.sh, spkbox.sh).
"""
import os
import subprocess
import sys

from pinball_decryptor.webui import rig as _rig

#: rigbox.sh's own exit codes: the container engine cannot see the game file,
#: and its Linux cannot make Spike 1's devices.  1-20 are the rigs'.
UNSEEN = 21
UNSEEN_TEXT = ("Docker cannot see the folder the game file is in. Move the "
               "file into your home folder (Downloads is fine), then press "
               "Start again.")

#: The screen of each maker's container: rigbox.sh's own table.  The password
#: is there because Screen Sharing refuses a screen without one.
VNC_PORTS = {"ap": 5903, "bof": 5904, "cgc": 5905, "dp": 5906, "pb": 5907,
             "pedretti": 5908, "p2k": 5909, "spike1": 5910}

NOCUSE = 22
NOCUSE_TEXT = ("This Mac's container program can't make the devices a Spike 1 "
               "machine has. Docker Desktop and colima can.")

NO_DOCKER = ("Docker not answering",
             "The game runs in a Linux container on this Mac.")

FIRST_START = ("on a Mac the game runs in a Linux container. The very first "
               "start also downloads it, which takes a few minutes.")


def in_box():
    """Does this machine run the rigs in the container (macOS)?  A function,
    so tests stub it rather than faking ``sys.platform``."""
    return sys.platform == "darwin"


def platform_ok():
    """The rigs' watch.sh runs as root: WSL gives the app a root without a
    password prompt, and in a Mac's container it is root.  A Linux desktop
    has neither."""
    return sys.platform in ("win32", "darwin")


def vnc_url(maker):
    return "vnc://:pinball@localhost:%d" % VNC_PORTS[maker]


def box_cmd(rig_dir, script, *args, env=()):
    """The command that runs *script* of the rig in *rig_dir* in its maker's
    container.  *env* goes to rigbox.sh, which hands on the settings the rigs
    read."""
    tools, folder = os.path.split(os.path.normpath(rig_dir))
    kind = folder[:-len("_emu")] if folder.endswith("_emu") else folder
    return (["/usr/bin/env"] + list(env)
            + ["bash", os.path.join(tools, "rigbox", "rigbox.sh"), kind, script]
            + [str(a) for a in args])


def open_screen(log, name, maker, cmd, shows="the game and its virtual playfield"):
    """Open the virtual playfield in the container (*cmd*: rig_cmd's
    ``playfield`` command, None when the game gave no switch table), then show
    the container's screen in Screen Sharing.  *shows*: what is on it.  *log* gets plain sentences
    beginning with *name*."""
    if cmd:
        try:
            out = subprocess.run(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=60,
                                 creationflags=_rig.CREATE_FLAGS)
            if out.returncode:
                log("%s: could not open the virtual playfield: %s"
                    % (name, out.stdout.decode("utf-8", "replace").strip()))
        except Exception as exc:                           # noqa: BLE001
            log("%s: could not open the virtual playfield: %s" % (name, exc))
    else:
        log("%s: the game is not running, so there is no picture to open." % name)
        return False
    url = vnc_url(maker)
    try:
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        log("%s: opening %s in Screen Sharing (VNC password: pinball)." % (name, shows))
    except Exception as exc:                               # noqa: BLE001
        log("%s: open %s in Screen Sharing to see the game (%s)."
            % (name, url, exc))
    return True
