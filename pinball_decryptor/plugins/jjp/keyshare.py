"""A key sharing stick: a JJP machine lends its security key to PAD (PAD-1416).

The machine side is ``tools/jjp_emu/padkeyshare.py``, a small USB/IP server.
This writes the USB stick that puts it on a machine, through the same hot fix
a mode stick uses (service menu, Update USB screen, Plus Minus Plus Minus,
ENTER twice: the game runs ``hotfix/runme.sh`` as root and reboots).  No
reinstall: scores, audits and settings in /jjpe/perm are not touched.

On the machine the server is started once per boot from ``rungame.sh`` (one
hook line after ``runonce.sh``, beside the modes' own) as its own systemd
unit, so the game restarting never stops it.  PAD's Emulate tab then takes the
key with "On another PC (network)" and the machine's address.  While PAD has
it, the game shows its own "SECURITY KEY MISSING" screen and rescans; when PAD
lets go the game starts again by itself.  A Sentinel HL Pro key is local
only, so the machine and a PC can never use it at the same time.

The stick runs on every JJP title: it checks for python3 and the kernel's
usbip-host driver first and changes nothing if either is missing.
"""

import hashlib
import os
import shutil
import time

from . import custom_modes as CM

ACTIONS = ("install", "remove")
STICK_DIR = "hotfix"
MARK = "PAD key sharing stick"
LOG = "padkeyshare_install.log"
HOOK_MARK = "# PAD key sharing:"
HOOK_LINES = [
    "",
    HOOK_MARK + " lends the security key to PAD on this network (padkeyshare.sh)",
    "[ -r $JJPEDIR/scripts/padkeyshare.sh ] && . $JJPEDIR/scripts/padkeyshare.sh",
]
RUNONCE_LINE = "$JJPEDIR/scripts/runonce.sh"
SERVER_LOG = "/jjpe/temp/padkeyshare.log"

PADKEYSHARE_SH = """#!/bin/sh
# PAD key sharing (PAD-1416).  Sourced by rungame.sh once per boot: starts the
# key server as its own systemd unit, so the game restarting never stops it.
# One server only: a start while it runs does nothing.  Where systemd-run
# cannot start it, it is started directly instead.
if [ -r $JJPEDIR/padkeyshare/padkeyshare.py ] \\
        && ! pgrep -f "padkeyshare/[p]adkeyshare.py" >/dev/null 2>&1; then
    if command -v systemd-run >/dev/null 2>&1 \\
            && systemd-run --unit=padkeyshare --quiet /usr/bin/python3 \\
                $JJPEDIR/padkeyshare/padkeyshare.py --log %(log)s >/dev/null 2>&1; then
        :
    else
        setsid /usr/bin/python3 $JJPEDIR/padkeyshare/padkeyshare.py \\
            --log %(log)s </dev/null >/dev/null 2>&1 &
    fi
    echo "PAD key sharing: the security key is offered to PAD on port 3240"
fi
""" % {"log": SERVER_LOG}

RUNME_SH = r"""#!/bin/dash
# @MARK@ (@TICKET@), written @WRITTEN@.
# Run by the game's own scripts/hotfix.sh from the service menu's Update USB
# screen (Plus, Minus, Plus, Minus, then ENTER twice); the game reboots after.
# Scores and settings in /jjpe/perm are never touched.
ACTION=@ACTION@
SRC=$(dirname "$0")
STICK=$(dirname "$SRC")
J=${JJPEDIR:-/jjpe/gen1}
LOG=${PAD_STICK_LOG:-/jjpe/temp/@LOG@}
MARK='@HOOKMARK@'
ANCHOR='@ANCHOR@'
say() {
    echo "$(date '+%F %T') $*" >> "$LOG"
    echo "$(date '+%F %T') $*" >> "$STICK/@LOG@" 2>/dev/null
}
fail() { say "FAILED: $*"; exit 1; }
say "@MARK@: $ACTION on $J"
unhook() {
    awk -v m="$MARK" '
        index($0, m) == 1 { h = 0; s = 1; next }
        s { s = 0; next }
        { if (h) print ""; h = 0 }
        $0 == "" { h = 1; next }
        { print }
        END { if (h) print "" }' "$J/scripts/rungame.sh" > "$J/scripts/rungame.sh.pad" || return 1
    cat "$J/scripts/rungame.sh.pad" > "$J/scripts/rungame.sh" && rm -f "$J/scripts/rungame.sh.pad"
}
case "$ACTION" in
remove)
    systemctl stop @NAME@ 2>/dev/null
    # one started without systemd, and a key it still holds: stop and hand back now
    pkill -f "@NAME@/@NAME@[.]py" 2>/dev/null
    # it takes a moment to go, and a new start does nothing while one is there (PAD-2787)
    for _wait in 1 2 3 4 5 6 7 8 9 10; do
        pgrep -f "@NAME@/@NAME@[.]py" >/dev/null 2>&1 || break
        sleep 0.5
    done
    V=${PAD_STICK_VHCI:-/sys/devices/platform/vhci_hcd.0}
    if [ -w "$V/detach" ]; then
        awk 'NR>1 && $3=="006" {print $2+0}' "$V/status" 2>/dev/null \
            | while read n; do echo "$n" > "$V/detach"; done
    fi
    if grep -q "^$MARK" "$J/scripts/rungame.sh"; then unhook || fail "could not edit rungame.sh"; fi
    rm -rf "$J/@NAME@" "$J/scripts/@NAME@.sh"
    sync; say "@GONE@"
    ;;
install)
    [ -r "$SRC/@NAME@/@NAME@.py" ] || fail "no @NAME@/@NAME@.py on the stick"
    ( cd "$SRC" && sha256sum -c --quiet @NAME@.sha256 ) >> "$LOG" 2>&1 \
        || fail "a file on the stick does not match what was written (copy it again)"
    PY=${PAD_STICK_PYTHON:-/usr/bin/python3}             # the two overrides are for tests only
    KMODS=${PAD_STICK_KMODS:-/lib/modules/$(uname -r)}
    [ -x "$PY" ] || fail "this machine has no $PY - nothing changed"
    if ! find "$KMODS" -name '@DRIVER@.ko*' 2>/dev/null | grep -q . \
            && ! grep -q '@DRIVER@' "$KMODS/modules.builtin" 2>/dev/null; then
        fail "this machine's system ($KMODS) has no @DRIVER@ driver - nothing changed"
    fi
    if ! grep -q "^$MARK" "$J/scripts/rungame.sh"; then
        n=$(awk -v a="$ANCHOR" '{ t = $0; gsub(/^[ \t]+|[ \t]+$/, "", t) } t == a { n++ } END { print n + 0 }' "$J/scripts/rungame.sh")
        [ "$n" = 1 ] || fail "rungame.sh has $n '$ANCHOR' lines, not 1 - not edited, nothing changed"
    fi
    mkdir -p "$J/@NAME@" && cp "$SRC/@NAME@/@NAME@.py" "$J/@NAME@/@NAME@.py" \
        && chmod 0644 "$J/@NAME@/@NAME@.py" || fail "could not copy @PART@"
    cp "$SRC/@NAME@.sh" "$J/scripts/@NAME@.sh" && chmod 0755 "$J/scripts/@NAME@.sh" \
        || fail "could not write scripts/@NAME@.sh"
    if ! grep -q "^$MARK" "$J/scripts/rungame.sh"; then
        awk -v a="$ANCHOR" -v m='@HOOK1@' -v g='@HOOK2@' '
            { print; t = $0; gsub(/^[ \t]+|[ \t]+$/, "", t) }
            t == a { print ""; print m; print g }' "$J/scripts/rungame.sh" > "$J/scripts/rungame.sh.pad" \
            && cat "$J/scripts/rungame.sh.pad" > "$J/scripts/rungame.sh" && rm -f "$J/scripts/rungame.sh.pad" \
            || fail "could not hook rungame.sh"
    fi
    sync
    say "INSTALLED: @DONE@"
    ;;
*)
    fail "unknown action $ACTION"
    ;;
esac
exit 0
"""

README = """PAD key sharing stick: %(what)s
Written %(written)s by PAD.

1. Copy the folder "hotfix" (and this file) to the top of a USB stick (FAT32).
2. Machine on, coin door open: open the service menu and go to its USB update
   screen (Software Update > USB Update), stick in. It says "No update data
   was found"; that is expected.
3. Hold the LEFT FLIPPER button and, still holding it, press
   Plus, Minus, Plus, Minus. It asks "Press ENTER to apply HOTFIX".
   Press ENTER, then ENTER again.
4. The game reboots. Take the stick out. What happened is written to
   %(log)s on the stick (and /jjpe/temp/%(log)s on the machine).

%(after)s
Scores, audits and settings are not touched.
"""

AFTER = {
    "install": (
        "From then on the machine offers its security key to PAD on the same\n"
        "network. In PAD's Emulate tab pick \"On another PC (network)\" and type\n"
        "the machine's IP address (leave Bus ID empty). While PAD uses the key\n"
        "the machine shows SECURITY KEY MISSING; when PAD stops, the game\n"
        "starts again by itself. Only one of them can use the key at a time.\n"),
    "remove": "The machine stops offering its key; the game is as it was.\n",
}


#: What makes this stick a key SHARING stick.  A key server stick (keyclient.py,
#: PAD-1936) is the same hot fix with its own values.
SHARE = {
    "name": "padkeyshare", "mark": MARK, "ticket": "PAD-1416", "log": LOG,
    "hook_mark": HOOK_MARK, "hook_lines": HOOK_LINES, "driver": "usbip-host",
    "part": "the key server", "script": PADKEYSHARE_SH,
    "readme_name": "PADKEYSHARE_README.txt", "readme": README, "after": AFTER,
    "done": "after the reboot the machine offers its security key to PAD on port 3240",
    "gone": "key sharing REMOVED: rungame.sh without its line, the key stays in the machine",
    "what": {"install": "the machine lends its security key to PAD",
             "remove": "take key sharing out again"},
}


def server_source(name="padkeyshare"):
    """padkeyshare.py's text, from the tools the app ships."""
    with open(os.path.join(CM.tools_dir(), name + ".py"), "rb") as f:
        return f.read()


def hotfix_owner(stick):
    """"" no hot fix, "pad" one of PAD's (a modes or key sharing stick,
    replaced freely), "other" someone else's (never overwritten)."""
    return CM.hotfix_on(stick)


def write_stick(out, action="install", kind=None):
    """Write the stick folder at *out*.  -> (ok, lines)."""
    kind = kind or SHARE
    if action not in ACTIONS:
        return False, ["refused: unknown action %r" % action]
    out = os.path.abspath(out)
    if not os.path.isdir(out):
        return False, ["refused: %s is not a folder" % out]
    if hotfix_owner(out) == "other":
        return False, ["refused: %s already has a hot fix that is not PAD's - use another stick, "
                       "or delete its hotfix folder first" % out]
    written = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    hot = os.path.join(out, STICK_DIR)
    if os.path.exists(hot):
        shutil.rmtree(hot)
    os.makedirs(hot)
    name = kind["name"]

    def write(rel, data):
        p = os.path.join(hot, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    if action == "install":
        src = server_source(name)
        write("%s/%s.py" % (name, name), src)
        write(name + ".sh", kind["script"])
        write(name + ".sha256", "%s  %s/%s.py\n" % (hashlib.sha256(src).hexdigest(), name, name))
    runme = RUNME_SH
    for k, v in (("@MARK@", kind["mark"]), ("@WRITTEN@", written), ("@ACTION@", action),
                 ("@LOG@", kind["log"]), ("@HOOKMARK@", kind["hook_mark"]),
                 ("@ANCHOR@", RUNONCE_LINE), ("@HOOK1@", kind["hook_lines"][1]),
                 ("@HOOK2@", kind["hook_lines"][2]), ("@NAME@", name),
                 ("@TICKET@", kind["ticket"]), ("@DRIVER@", kind["driver"]),
                 ("@PART@", kind["part"]), ("@DONE@", kind["done"]), ("@GONE@", kind["gone"])):
        runme = runme.replace(k, v)
    write("runme.sh", runme)
    what = kind["what"][action]
    with open(os.path.join(out, kind["readme_name"]), "wb") as f:
        f.write((kind["readme"] % {"what": what, "written": written, "log": kind["log"],
                                   "after": kind["after"][action]})
                .replace("\n", "\r\n").encode())
    return True, ["wrote %s: %s" % (hot, what)]
