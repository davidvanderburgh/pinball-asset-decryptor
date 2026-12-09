"""Set a JJP machine up for the key server in one go (PAD-1936).

Two ways, both without a reinstall (scores, audits and settings in
/jjpe/perm are not touched):

* :func:`write_stick`: one small USB hot fix that turns on PAD's remote
  access on the machine (core/ssh_jjp.py: key-only, it lets in the PC that
  wrote the stick and nobody else) AND installs the key client
  (keyclient.py).  Until now remote access went on only with a full install
  from a PAD build.
* :func:`over_network`: for a machine that already has remote access, the
  key client is installed (or taken out) over SSH and started at once.

On the stick the key client's own hot fix sits whole in ``hotfix/keyclient``
and the setup script runs it, so there is one copy of that logic.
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
MARK = "PAD machine setup stick"
LOG = "padsetup_install.log"
README_NAME = "PADSETUP_README.txt"
REMOTE = ("dropbear", "dropbearkey", "sftp-server", "sshd", "unit")
UNIT_NAME = "pad-sshd"

RUNME_SH = r"""#!/bin/dash
# @MARK@ (PAD-1936), written @WHEN@.
# Run by the game's own scripts/hotfix.sh from the service menu's Update USB
# screen (Plus, Minus, Plus, Minus, then ENTER twice); the game reboots after.
# Scores and settings in /jjpe/perm are never touched.
ACTION=@ACTION@
SRC=$(dirname "$0")
STICK=$(dirname "$SRC")
R=${PAD_STICK_ROOT:-}                               # a root to work in: tests only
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
    dash "$SRC/keyclient/runme.sh" || fail "remote access is on, but key borrowing was not set up (see padkeyclient_install.log)"
    say "INSTALLED: after the reboot the machine borrows its security key from the PC running PAD's key server"
    ;;
remove)
    [ -r "$SRC/keyclient/runme.sh" ] && dash "$SRC/keyclient/runme.sh"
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
    "install": (
        "Turns on PAD's remote access on this machine and makes the machine "
        "borrow its security key from the PC that runs PAD's key server. "
        "Nothing is reinstalled: scores, audits and settings stay.\n\n"
        "Remote access lets in only the PC that wrote this stick, with its "
        "own key. No password works."),
    "remove": (
        "Takes out what the setup stick put on this machine: remote access "
        "and key borrowing. The machine needs its own key plugged in again."),
}
# what to do once the machine has restarted (also on the tab)
AFTER = {
    "install": (
        "Plug the key into the PC and pick this game for it on PAD's Key "
        "Server tab. The machine shows SECURITY KEY MISSING until the key "
        "arrives, then the game starts by itself. A key plugged into the "
        "machine itself is always used first. PAD's Network tab finds the "
        "machine on your network."),
    "remove": "",
}


def readme(action):
    """The stick's text file for *action*, wrapped for Notepad."""
    def wrap(text, indent=""):
        return "\n\n".join(textwrap.fill(p, 74, initial_indent=indent,
                                         subsequent_indent=" " * len(indent))
                           for p in text.split("\n\n"))
    steps = "\n".join(wrap(t, "%d. " % i) for i, t in enumerate(STEPS, 1))
    after = AFTER[action]
    return README % {
        "what": wrap(WHAT[action]), "steps": steps, "log": LOG,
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


def runme(action):
    puts = "\n".join('    put %s %s %o' % (n, ssh_jjp.FILES[n], ssh_jjp.mode_of(n))
                     for n in REMOTE)
    gone = "".join(' "$R%s"' % ssh_jjp.FILES[n] for n in REMOTE)
    text = RUNME_SH
    for k, v in (("@MARK@", MARK), ("@ACTION@", action), ("@LOG@", LOG),
                 ("@WHEN@", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
                 ("@PUTS@", puts), ("@GONE@", gone), ("@UNIT@", ssh_jjp.UNIT),
                 ("@HOOK@", ssh_jjp.HOOK), ("@UNIT_NAME@", UNIT_NAME),
                 ("@WANTS@", os.path.dirname(ssh_jjp.HOOK).replace("\\", "/"))):
        text = text.replace(k, v)
    return text


def _public_keys():
    from ...core import pad_ssh_key
    return pad_ssh_key.public_line()


def write_stick(out, action="install", server="", public_keys=None):
    """Write the setup stick folder at *out*.  *public_keys*: the keys the
    machine lets in (default: this PC's own PAD key).  -> (ok, lines)."""
    if action not in ACTIONS:
        return False, ["refused: unknown action %r" % action]
    try:
        files = _remote_files(public_keys if public_keys is not None
                              else _public_keys())
    except Exception as e:                                 # noqa: BLE001
        return False, ["refused: remote access cannot be put on the stick: %s" % e]
    ok, lines = keyclient.write_stick(out, action, server)   # refuses a stranger's hot fix
    if not ok:
        return ok, lines
    hot = os.path.join(out, "hotfix")
    inner = os.path.join(out, "hotfix.pad")
    shutil.rmtree(inner, ignore_errors=True)
    os.rename(hot, inner)
    os.makedirs(os.path.join(hot, "remote"))
    os.rename(inner, os.path.join(hot, "keyclient"))
    try:
        os.remove(os.path.join(out, keyclient.README_NAME))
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
        f.write(runme(action).encode())
    text = readme(action)
    with open(os.path.join(out, README_NAME), "wb") as f:
        f.write(text.replace("\n", "\r\n").encode())
    return True, ["wrote %s: %s" % (hot, {
        "install": "remote access and key borrowing for a JJP machine",
        "remove": "take remote access and key borrowing out again"}[action])]


# ------------------------------------------------------------ over the network
WORK = "/tmp/pad_keyclient"
NETWORK_SH = """set -u
rm -rf %(work)s && mkdir -p %(work)s && tar -xf - -C %(work)s || { echo "could not unpack on the machine"; exit 1; }
J=/jjpe/gen1
[ -f $J/setenv.sh ] || { echo "this is not a Jersey Jack machine"; exit 1; }
if ! JJPEDIR=$J dash %(work)s/hotfix/runme.sh; then
    tail -n 1 /jjpe/temp/%(log)s 2>/dev/null; rm -rf %(work)s; exit 1
fi
if [ %(action)s = install ]; then
    export JJPEDIR=$J
    . $J/scripts/padkeyclient.sh >/dev/null
else
    pkill -f "padkeyclient/[p]adkeyclient.py" 2>/dev/null
fi
rm -rf %(work)s
echo done
"""


def _tar(folder):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(folder, arcname="hotfix")
    return buf.getvalue()


def over_network(address, action="install", server="", log=None, connect=None):
    """Install (or take out) the key client on the machine at *address*
    over PAD's remote access, and start it at once.  -> (ok, text)."""
    if action not in ACTIONS:
        return False, "unknown action %r" % action
    from ...core import remote_send
    tmp = pad_temp.mkdtemp(prefix="pad_jjp_keyclient_")
    try:
        ok, lines = keyclient.write_stick(tmp, action, server)
        if not ok:
            return False, lines[-1].replace("refused: ", "")
        data = _tar(os.path.join(tmp, "hotfix"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        machine = (connect or remote_send.connect)(address, log)
    except remote_send.SendError as e:
        return False, str(e)
    try:
        rc, out = machine.sh(NETWORK_SH % {"work": WORK, "action": action,
                                           "log": keyclient.LOG},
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
    return True, ("The machine is borrowing its key from the network now."
                  if action == "install" else
                  "The machine no longer borrows a key. It needs its own key again.")
