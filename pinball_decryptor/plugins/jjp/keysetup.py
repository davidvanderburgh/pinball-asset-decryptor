"""Set a JJP machine up to borrow or lend its security key in one go
(PAD-1936, PAD-2787).

Two roles.  "borrow": the key stays in a PC running PAD's key server and the
machine asks for it (keyclient.py).  "lend": the key stays in the machine and
PAD borrows it from there (keyshare.py).  A machine has one role at a time: a
lending machine whose key is out must not go and ask the network for one, so
setting one role up takes the other off, once the new one is in.

Two ways, both without a reinstall (scores, audits and settings in
/jjpe/perm are not touched):

* :func:`write_stick`: one small USB hot fix that turns on PAD's remote
  access on the machine (core/ssh_jjp.py: key-only, it lets in the PC that
  wrote the stick and nobody else) AND sets the role up.  Until PAD-1936
  remote access went on only with a full install from a PAD build.
* :func:`over_network`: for a machine that already has remote access, the
  role is installed (or taken out) over SSH and started at once.

On the stick each part's own hot fix sits whole in ``hotfix/keyclient`` and
``hotfix/keyshare`` (one installs, the other removes; a take-off stick removes
both) and the setup script runs them, so there is one copy of that logic.
"""

import hashlib
import io
import os
import shutil
import tarfile
import tempfile
import textwrap
import time

from ...core import pad_temp, ssh_jjp
from . import keyclient, keyshare

ACTIONS = keyshare.ACTIONS
#: role -> the part (its folder on the stick) that does it
ROLES = {"borrow": "keyclient", "lend": "keyshare"}
MARK = "PAD machine setup stick"
LOG = "padsetup_install.log"
README_NAME = "PADSETUP_README.txt"
REMOTE = ("dropbear", "dropbearkey", "sftp-server", "sshd", "unit")
UNIT_NAME = "pad-sshd"

RUNME_SH = r"""#!/bin/dash
# @MARK@ (PAD-1936, PAD-2787), written @WHEN@.
# Run by the game's own scripts/hotfix.sh from the service menu's Update USB
# screen (Plus, Minus, Plus, Minus, then ENTER twice); the game reboots after.
# Scores and settings in /jjpe/perm are never touched.
ACTION=@ACTION@
SRC=$(dirname "$0")
STICK=$(dirname "$SRC")
R=${PAD_STICK_ROOT:-}                               # a root to work in: tests only
J=${JJPEDIR:-/jjpe/gen1}
LOG=${PAD_STICK_LOG:-/jjpe/temp/@LOG@}
KEYS="$R/root/.ssh/authorized_keys"
say() {
    echo "$(date '+%F %T') $*" >> "$LOG"
    echo "$(date '+%F %T') $*" >> "$STICK/@LOG@" 2>/dev/null
}
fail() { say "FAILED: $*"; exit 1; }
say "@MARK@: $ACTION"
put() {                                             # put <file on the stick> <path> <mode>
    mkdir -p "$(dirname "$R$2")" && cp "$SRC/remote/$1" "$R$2.pad" && chmod "$3" "$R$2.pad" \
        && mv -f "$R$2.pad" "$R$2" || fail "could not write $2"
}
without_our_key() {                                 # the trusted keys, minus this PC's
    [ -f "$KEYS" ] || return 0
    grep -vxF -f "$SRC/remote/authorized_keys" "$KEYS" > "$KEYS.pad"
    cat "$KEYS.pad" > "$KEYS"; rm -f "$KEYS.pad"
}
case "$ACTION" in
install)
    [ "$(uname -m)" = x86_64 ] || fail "this is not a JJP machine's kind of computer - nothing changed"
    [ -d "$R/etc/systemd/system" ] || fail "this machine's system has no systemd - nothing changed"
    ( cd "$SRC" && sha256sum -c --quiet remote.sha256 ) >> "$LOG" 2>&1 \
        || fail "a file on the stick does not match what was written (copy it again)"
@PUTS@
    mkdir -p "$R/root/.ssh" && chmod 700 "$R/root/.ssh" || fail "could not make /root/.ssh"
    without_our_key
    cat "$SRC/remote/authorized_keys" >> "$KEYS" && chmod 600 "$KEYS" || fail "could not trust this PC's key"
    mkdir -p "$R@WANTS@" && ln -sf @UNIT@ "$R@HOOK@" || fail "could not switch remote access on"
    if [ -z "$R" ]; then
        systemctl daemon-reload >> "$LOG" 2>&1
        systemctl restart @UNIT_NAME@ >> "$LOG" 2>&1
    fi
    sync
    say "remote access ON: only the PC that wrote this stick gets in, with its own key"
    dash "$SRC/@PART@/runme.sh" || fail "remote access is on, but key @ROLE@ing was not set up (see pad@PART@_install.log)"
    # the other role goes only now: a machine that could not take the new one keeps what it had
    if [ -e "$J/pad@OTHER@" ] || [ -e "$J/scripts/pad@OTHER@.sh" ]; then
        dash "$SRC/@OTHER@/runme.sh" || fail "could not take the machine's earlier key setup off (see pad@OTHER@_install.log)"
    fi
    say "INSTALLED: @DONE@"
    ;;
remove)
    dash "$SRC/keyclient/runme.sh"
    dash "$SRC/keyshare/runme.sh"
    if [ -z "$R" ]; then
        systemctl disable --now @UNIT_NAME@ >> "$LOG" 2>&1
    fi
    rm -f "$R@HOOK@"@GONE@
    without_our_key
    # PAD-1997: what install made and nothing else uses goes too (only when empty), so the root is stock again
    [ -s "$KEYS" ] || rm -f "$KEYS"
    rmdir "$R/root/.ssh" "$R/usr/local/libexec" 2>/dev/null
    sync
    say "REMOVED: no remote access, and the machine needs its own key again"
    ;;
*)
    fail "unknown action $ACTION"
    ;;
esac
exit 0
"""

# How to run the stick on the machine.  One list for the stick's own text
# file and the Key Server tab's "Set up a JJP machine" card (PAD-1943: most
# people never open the file).
STEPS = (
    "Machine on, coin door open: open the service menu and go to Software "
    "Update > USB Update.",
    "Put the stick in. The machine says \"No update data was found\". That "
    "is expected.",
    "Hold the LEFT FLIPPER button and, still holding it, press Plus, Minus, "
    "Plus, Minus. The machine asks \"Press ENTER to apply HOTFIX\".",
    "Press ENTER, then ENTER again.",
    "The game restarts. Take the stick out.",
)

README = """PAD machine setup stick (PAD-1936)
===================================

What it does
------------
%(what)s

How to run it on the machine
----------------------------
The folder "hotfix" and this file go at the top of a USB stick (FAT32).
PAD's Key Server tab writes them there.

%(steps)s

%(after)s
What was done is written to %(log)s on this stick.
"""

WHAT = {
    "borrow": (
        "Turns on PAD's remote access on this machine and makes the machine "
        "borrow its security key from the PC that runs PAD's key server. "
        "Nothing is reinstalled: scores, audits and settings stay.\n\n"
        "Remote access lets in only the PC that wrote this stick, with its "
        "own key. No password works."),
    "lend": (
        "Turns on PAD's remote access on this machine and makes the machine "
        "lend its security key to PAD on the same network. The key stays "
        "plugged into the machine. Nothing is reinstalled: scores, audits "
        "and settings stay.\n\n"
        "Remote access lets in only the PC that wrote this stick, with its "
        "own key. No password works."),
    "remove": (
        "Takes out what the setup stick put on this machine: remote access, "
        "and key borrowing or lending. The machine needs its own key plugged "
        "in again."),
}
# what to do once the machine has restarted (also on the tab)
AFTER = {
    "borrow": (
        "Plug the key into the PC and pick this game for it on PAD's Key "
        "Server tab. The machine shows SECURITY KEY MISSING until the key "
        "arrives, then the game starts by itself. A key plugged into the "
        "machine itself is always used first. PAD's Network tab finds the "
        "machine on your network."),
    "lend": (
        "Leave the key in the machine and the machine switched on. In PAD's "
        "Emulate tab pick \"On another PC (network)\", type the machine's "
        "network address and leave Bus ID empty. PAD's Network tab finds the "
        "machine and shows its address.\n\n"
        "While PAD has the key the machine shows SECURITY KEY MISSING. When "
        "PAD stops, the key goes back and the game starts again by itself. "
        "The machine and PAD cannot use the key at the same time."),
    "remove": "",
}


def readme(action, role="borrow"):
    """The stick's text file for *action*, wrapped for Notepad."""
    text = role if action == "install" else action
    def wrap(words, indent=""):
        return "\n\n".join(textwrap.fill(p, 74, initial_indent=indent,
                                         subsequent_indent=" " * len(indent))
                           for p in words.split("\n\n"))
    steps = "\n".join(wrap(t, "%d. " % i) for i, t in enumerate(STEPS, 1))
    after = AFTER[text]
    return README % {
        "what": wrap(WHAT[text]), "steps": steps, "log": LOG,
        "after": ("Afterwards\n----------\n%s\n" % wrap(after)) if after else ""}


def _remote_files(public_keys):
    """{name: bytes} of what remote access puts on the machine."""
    config = {"enabled": True, "public_keys": public_keys}
    files = {n: ssh_jjp.payload_bytes(n, config) for n in REMOTE}
    files["authorized_keys"] = ssh_jjp.payload_bytes("authorized_keys", config)
    if not files["authorized_keys"].strip():
        raise ValueError("this PC has no remote access key")
    if not files["authorized_keys"].endswith(b"\n"):
        files["authorized_keys"] += b"\n"
    return files


def _parts(role):
    """(the part that does *role*, the one that does the other)."""
    if role not in ROLES:
        raise ValueError("unknown role %r" % role)
    part = ROLES[role]
    return part, next(p for p in ROLES.values() if p != part)


def _write_part(out, part, action, server=""):
    """One part's own hot fix, written whole at *out*.  -> (ok, lines)."""
    if part == "keyclient":
        return keyclient.write_stick(out, action, server)
    return keyshare.write_stick(out, action)


def runme(action, role="borrow"):
    part, other = _parts(role)
    kind = keyclient.kind() if part == "keyclient" else keyshare.SHARE
    puts = "\n".join('    put %s %s %o' % (n, ssh_jjp.FILES[n], ssh_jjp.mode_of(n))
                     for n in REMOTE)
    gone = "".join(' "$R%s"' % ssh_jjp.FILES[n] for n in REMOTE)
    text = RUNME_SH
    for k, v in (("@MARK@", MARK), ("@ACTION@", action), ("@LOG@", LOG),
                 ("@PART@", part), ("@OTHER@", other), ("@ROLE@", role),
                 ("@DONE@", kind["done"]),
                 ("@WHEN@", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
                 ("@PUTS@", puts), ("@GONE@", gone), ("@UNIT@", ssh_jjp.UNIT),
                 ("@HOOK@", ssh_jjp.HOOK), ("@UNIT_NAME@", UNIT_NAME),
                 ("@WANTS@", os.path.dirname(ssh_jjp.HOOK).replace("\\", "/"))):
        text = text.replace(k, v)
    return text


def _public_keys():
    from ...core import pad_ssh_key
    return pad_ssh_key.public_line()


def write_stick(out, action="install", server="", public_keys=None,
                role="borrow"):
    """Write the setup stick folder at *out*.  *role*: "borrow" (the key is
    in a PC) or "lend" (it stays in the machine).  *public_keys*: the keys
    the machine lets in (default: this PC's own PAD key).  -> (ok, lines)."""
    if action not in ACTIONS:
        return False, ["refused: unknown action %r" % action]
    part, other = _parts(role)
    try:
        files = _remote_files(public_keys if public_keys is not None
                              else _public_keys())
    except Exception as e:                                 # noqa: BLE001
        return False, ["refused: remote access cannot be put on the stick: %s" % e]
    hot = os.path.join(out, "hotfix")
    inner = {p: os.path.join(out, "hotfix.%s.pad" % p) for p in (part, other)}
    for p, act in ((part, action), (other, "remove")):
        ok, lines = _write_part(out, p, act, server if p == part else "")   # refuses a stranger's hot fix
        if not ok:
            return ok, lines
        shutil.rmtree(inner[p], ignore_errors=True)
        os.rename(hot, inner[p])
    os.makedirs(os.path.join(hot, "remote"))
    for p, folder in inner.items():
        os.rename(folder, os.path.join(hot, p))
    for name in (keyclient.README_NAME, keyshare.SHARE["readme_name"]):
        try:
            os.remove(os.path.join(out, name))
        except OSError:
            pass
    sums = []
    for name, data in sorted(files.items()):
        with open(os.path.join(hot, "remote", name), "wb") as f:
            f.write(data)
        sums.append("%s  remote/%s\n" % (hashlib.sha256(data).hexdigest(), name))
    with open(os.path.join(hot, "remote.sha256"), "wb") as f:
        f.write("".join(sums).encode())
    with open(os.path.join(hot, "runme.sh"), "wb") as f:
        f.write(runme(action, role).encode())
    text = readme(action, role)
    with open(os.path.join(out, README_NAME), "wb") as f:
        f.write(text.replace("\n", "\r\n").encode())
    return True, ["wrote %s: %s" % (
        hot, "remote access and key %sing for a JJP machine" % role
        if action == "install" else
        "take remote access and key borrowing or lending out again")]


# ------------------------------------------------------------ over the network
#: The bracket in the pgrep pattern keeps it from finding this very script,
#: which is on the remote shell's own command line.
WORK = "/tmp/pad_keyclient"
NETWORK_SH = """set -u
rm -rf %(work)s && mkdir -p %(work)s && tar -xf - -C %(work)s || { echo "could not unpack on the machine"; exit 1; }
J=/jjpe/gen1
[ -f $J/setenv.sh ] || { echo "this is not a Jersey Jack machine"; exit 1; }
if ! JJPEDIR=$J dash %(work)s/hotfix/runme.sh; then
    tail -n 1 /jjpe/temp/%(log)s 2>/dev/null; rm -rf %(work)s; exit 1
fi
if [ %(action)s = remove ] || [ -e $J/pad%(other)s ] || [ -e $J/scripts/pad%(other)s.sh ]; then
    if ! JJPEDIR=$J dash %(work)s/hotfix/%(other)s/runme.sh; then
        tail -n 1 /jjpe/temp/pad%(other)s_install.log 2>/dev/null; rm -rf %(work)s; exit 1
    fi
fi
rm -rf %(work)s
if [ %(action)s = install ]; then
    export JJPEDIR=$J
    . $J/scripts/pad%(part)s.sh >/dev/null
    sleep 1
    pgrep -f "pad%(part)s/[p]ad%(part)s.py" >/dev/null || { echo "It is installed but did not start. Restart the machine."; exit 1; }
fi
echo done
"""


def _tar(folder):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(folder, arcname="hotfix")
    return buf.getvalue()


def over_network(address, action="install", server="", log=None, connect=None,
                 role="borrow"):
    """Make the machine at *address* borrow or lend its key over PAD's
    remote access, at once ("remove": neither).  -> (ok, text)."""
    if action not in ACTIONS:
        return False, "unknown action %r" % action
    part, other = _parts(role)
    from ...core import remote_send
    tmp = pad_temp.mkdtemp(prefix="pad_jjp_keyclient_")
    try:
        off = os.path.join(tmp, "off")
        os.makedirs(off)
        for folder, p, act in ((tmp, part, action), (off, other, "remove")):
            ok, lines = _write_part(folder, p, act, server if p == part else "")
            if not ok:
                return False, lines[-1].replace("refused: ", "")
        os.rename(os.path.join(off, "hotfix"), os.path.join(tmp, "hotfix", other))
        data = _tar(os.path.join(tmp, "hotfix"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        machine = (connect or remote_send.connect)(address, log)
    except remote_send.SendError as e:
        return False, str(e)
    try:
        rc, out = machine.sh(NETWORK_SH % {"work": WORK, "action": action,
                                           "part": part, "other": other,
                                           "log": "pad%s_install.log" % part},
                             stdin=data, timeout=120, check=False)
    except remote_send.SendError as e:
        return False, str(e)
    finally:
        try:
            machine.close()
        except Exception:                                  # noqa: BLE001
            pass
    said = " ".join((out or "").strip().splitlines()[-1:])
    if rc != 0:
        return False, said.split("FAILED: ")[-1] or "The machine refused it."
    if action == "remove":
        return True, ("The machine no longer borrows or lends a key. It needs "
                      "its own key plugged in.")
    if role == "lend":
        return True, "The machine lends its key to PAD now."
    return True, "The machine is borrowing its key from the network now."
