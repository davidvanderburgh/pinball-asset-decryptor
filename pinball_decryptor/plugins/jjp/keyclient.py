"""A key server stick: a JJP machine borrows its security key from a PC
(PAD-1936).

The keys stay plugged into one always-on PC running PAD's key server
(pinball_decryptor/keyserver).  This writes the USB stick that puts the
machine side, ``tools/jjp_emu/padkeyclient.py``, on a machine: the same hot
fix a key sharing stick uses (keyshare.py), with its own files.  No
reinstall: scores, audits and settings in /jjpe/perm are not touched.

On the machine the client is started once per boot from ``rungame.sh`` as
its own systemd unit.  It asks the network for this game's key and attaches
it; the game's own "SECURITY KEY MISSING" screen rescans until it is there.
A key plugged into the machine itself always wins: nothing is borrowed.

The stick runs on every JJP title: it checks for python3 and the kernel's
vhci-hcd driver first and changes nothing if either is missing.
"""

import re

from . import keyshare

ACTIONS = keyshare.ACTIONS
MARK = "PAD key server stick"
LOG = "padkeyclient_install.log"
HOOK_MARK = "# PAD key server:"
HOOK_LINES = [
    "",
    HOOK_MARK + " borrows the security key from a PC on this network (padkeyclient.sh)",
    "[ -r $JJPEDIR/scripts/padkeyclient.sh ] && . $JJPEDIR/scripts/padkeyclient.sh",
]
CLIENT_LOG = "/jjpe/temp/padkeyclient.log"
README_NAME = "PADKEYCLIENT_README.txt"

PADKEYCLIENT_SH = """#!/bin/sh
# PAD key server (PAD-1936).  Sourced by rungame.sh once per boot: starts the
# key client as its own systemd unit, so the game restarting never stops it.
# One client only: a start while it runs does nothing.  Where systemd-run
# cannot start it, it is started directly instead.
if [ -r $JJPEDIR/padkeyclient/padkeyclient.py ] \\
        && ! pgrep -f "padkeyclient/[p]adkeyclient.py" >/dev/null 2>&1; then
    if command -v systemd-run >/dev/null 2>&1 \\
            && systemd-run --unit=padkeyclient --quiet /usr/bin/python3 \\
                $JJPEDIR/padkeyclient/padkeyclient.py --log %(log)s \\
                --state $JJPEDIR/padkeyclient/server%(server)s >/dev/null 2>&1; then
        :
    else
        setsid /usr/bin/python3 $JJPEDIR/padkeyclient/padkeyclient.py \\
            --log %(log)s --state $JJPEDIR/padkeyclient/server%(server)s \\
            </dev/null >/dev/null 2>&1 &
    fi
    echo "PAD key server: borrowing the security key from the network"
fi
"""

AFTER = {
    "install": (
        "From then on the machine borrows its security key from the PC that\n"
        "runs PAD's key server, on the same network. Plug the key into that\n"
        "PC and pick this game for it in the key server's window. The machine\n"
        "shows SECURITY KEY MISSING until the key arrives, then the game\n"
        "starts by itself. A key plugged into the machine itself is always\n"
        "used first. Only one machine or PC can use a key at a time, and the\n"
        "PC has to be on for the game to start.\n"),
    "remove": ("The machine stops borrowing a key; it needs its own key "
               "plugged in again.\n"),
}


def server_args(server=""):
    """The client's ``--server`` for a PC named on the stick: its name or
    address, kept to what a host[:port] can hold."""
    server = (server or "").strip()
    if not server:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._-]+(:[0-9]{1,5})?", server):
        raise ValueError("not a PC's name or address: %r" % server)
    return " --server " + server


def kind(server=""):
    """What makes the stick a key SERVER stick (see keyshare.SHARE)."""
    return {
        "name": "padkeyclient", "mark": MARK, "ticket": "PAD-1936", "log": LOG,
        "hook_mark": HOOK_MARK, "hook_lines": HOOK_LINES, "driver": "vhci-hcd",
        "part": "the key client",
        "script": PADKEYCLIENT_SH % {"log": CLIENT_LOG,
                                     "server": server_args(server)},
        "readme_name": README_NAME, "readme": keyshare.README.replace(
            "PAD key sharing stick", MARK), "after": AFTER,
        "done": "after the reboot the machine borrows its security key from "
                "the PC running PAD's key server",
        "gone": "key server REMOVED: rungame.sh without its line, the machine "
                "needs its own key again",
        "what": {"install": "the machine borrows its security key from a PC",
                 "remove": "take key borrowing out again"},
    }


def write_stick(out, action="install", server=""):
    """Write the stick folder at *out*.  *server* names the PC to ask
    directly as well as the network (needed only where the machine's
    network does not pass broadcasts).  -> (ok, lines)."""
    try:
        k = kind(server)
    except ValueError as e:
        return False, ["refused: %s" % e]
    return keyshare.write_stick(out, action, kind=k)
