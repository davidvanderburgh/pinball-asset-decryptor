"""The JJP security key on ANOTHER PC, over the network (USB/IP, PAD-529).

The purple Sentinel key normally sits in this PC and usbipd-win hands it to
WSL.  Someone who also runs their games on the real machine moves that key
back and forth all day.  This keeps it in one always-on PC (the "key server",
running usbipd-win or Linux usbipd) and attaches it into WSL over the LAN.

THE MECHANISM IS THE ONE WE ALREADY USE.  ``usbipd attach --wsl`` is itself a
USB/IP client run inside WSL against the Windows host: the device lands on
the WSL kernel's vhci-hcd and shows in /sys/bus/usb/devices like any local
one.  Here that client is pointed at another server.  usbipd-win cannot pull
from a remote server (it is a server only), so the attach runs INSIDE WSL
with the static ``usbip`` client usbipd-win ships in its ``WSL`` folder, or
the distro's own ``usbip`` where that is all there is.  Everything after the
attach - the sysfs probe, aksusbd/hasplmd, the game - is unchanged.

ONE KEY, SEVERAL USERS.  An extract and an emulator run can both want the
key, and a retry or the cleanup of one must never pull it out from under the
other.  So nobody detaches by hardware id or with ``--port=all``: every user
holds a LEASE (a file under /mnt/wsl, which every distro shares and a WSL
restart clears together with the attachments themselves) and the port is
detached only when the last lease goes.  A key that was already attached
when we came - by hand, or by something that is not us - gets a lease no one
ever gives back, so it is left exactly as it was found.

All HASP keys are 0529:0001, so a server with several titles' keys on a hub
is told apart by BUS ID, never by hardware id.  An EMPTY bus id means "the
one key the server has" (PAD-1416): the attachment already made from that
server, else the only 0529:0001 the server lists.  A JJP machine lending its
own key (tools/jjp_emu/padkeyshare.py, put on by a key sharing stick, see
keyshare.py) has just one, so its owner types only the machine's address.
"""

import base64
import json
import os
import re
import shlex
from collections import namedtuple

#: settings.json key: {"where": "local"|"usbip", "server": "host[:port]",
#: "busid": "1-4" or "" (the server's one key)}
SETTINGS_KEY = "jjp_remote_key"
#: Overrides the settings, for a headless run: "host[:port]/busid", or
#: "host[:port]" for the server's one key.
ENV = "JJP_DONGLE_REMOTE"
#: The USB/IP port both usbipd-win and Linux usbipd listen on.
DEFAULT_PORT = 3240
#: Where usbipd-win keeps its static Linux client.
USBIPD_WIN_CLIENT = r"C:\Program Files\usbipd-win\WSL\usbip"

Remote = namedtuple("Remote", "host port busid")

_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252}[A-Za-z0-9])?$")
_BUSID = re.compile(r"^[0-9]{1,3}-[0-9]{1,3}(?:\.[0-9]{1,3}){0,6}$")
_TAG = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class RemoteKeyError(Exception):
    """An attach or release that did not happen.  ``kind`` says which fault
    it was, so the caller can word it: ``noclient``, ``novhci``,
    ``unreachable``, ``busy`` (the key is in use by another PC),
    ``notexported`` (the server does not offer that bus id), ``nokey`` (no
    bus id given and the server offers no key), ``several`` (no bus id given
    and the server offers more than one) or ``failed``."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def parse_server(text):
    """``"host"`` or ``"host:port"`` -> (host, port).  ValueError with a
    sentence for the user when it is not one.  Only names and IPv4 addresses:
    the value travels through a shell, so nothing else gets in."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Type the key server's name or IP address.")
    host, sep, port = text.rpartition(":")
    if not sep:
        host, port = text, ""
    if not _HOST.match(host) or ".." in host:
        raise ValueError("%r is not a computer name or IPv4 address." % host)
    if port:
        if not port.isdigit() or not 0 < int(port) < 65536:
            raise ValueError("%r is not a port number." % port)
        return host, int(port)
    return host, DEFAULT_PORT


def parse_busid(text, optional=False):
    """A USB/IP bus id as the server lists it: ``1-4``, ``3-1.2``.  With
    *optional*, empty is fine too: the server's one key."""
    text = (text or "").strip()
    if optional and not text:
        return ""
    if not _BUSID.match(text):
        raise ValueError("Type the key's bus ID as the server lists it, "
                         "like 1-4.")
    return text


def from_settings(entry):
    """The Remote a settings entry names, or None for the key in this PC (and
    for an entry that is not complete or not valid: a half-typed server never
    sends an extract off to a host that does not exist)."""
    if not isinstance(entry, dict) or entry.get("where") != "usbip":
        return None
    try:
        host, port = parse_server(entry.get("server"))
        return Remote(host, port, parse_busid(entry.get("busid"), True))
    except ValueError:
        return None


def problem_of(entry):
    """Why an entry that picks the key on another PC cannot be used, as a
    sentence for the user; "" when it can, or when it picks this PC.

    from_settings() reads a half-typed entry as "the key in this PC", which
    is right for the extract's choice of path but wrong for what to DO: the
    user said the key is elsewhere, so attaching this PC's key (another
    title's, often) only ends in "key not accepted" (PAD-1960)."""
    if not isinstance(entry, dict) or entry.get("where") != "usbip":
        return ""
    try:
        parse_server(entry.get("server"))
        parse_busid(entry.get("busid"), True)
    except ValueError as exc:
        return ("The key is set to be on another PC, but the key server "
                "is not filled in right. %s" % exc)
    return ""


_current = {"set": False, "remote": None, "problem": ""}


def configure(entry):
    """What the app's settings say, handed over by the window that owns them
    (the Emulate JJP tab), so an extract in this process uses the same key
    without reading the settings file behind the app's back."""
    _current["set"] = True
    _current["remote"] = from_settings(entry)
    _current["problem"] = problem_of(entry)
    return _current["remote"]


def _env_entry():
    env = os.environ.get(ENV, "").strip()
    if not env:
        return None
    server, sep, busid = env.rpartition("/")
    if not sep:
        server, busid = env, ""
    return {"where": "usbip", "server": server, "busid": busid}


def problem():
    """Why the key on another PC that was asked for cannot be used ("" when
    nothing is wrong), read from the same place :func:`current` reads.  A
    caller that sees one must stop, never fall back to this PC's key."""
    entry = _env_entry()
    if entry is not None:
        return problem_of(entry)
    if _current["set"]:
        return _current["problem"]
    try:
        from ...core.config import SETTINGS_FILE
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return problem_of(json.load(f).get(SETTINGS_KEY))
    except (OSError, ValueError, AttributeError):
        return ""


def current():
    """The key server to use, or None for the key in this PC.

    ``JJP_DONGLE_REMOTE=host[:port]/busid`` wins; then what :func:`configure`
    was given; then the saved settings, for a process with no window."""
    entry = _env_entry()
    if entry is not None:
        return from_settings(entry)
    if _current["set"]:
        return _current["remote"]
    try:
        from ...core.config import SETTINGS_FILE
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return from_settings(json.load(f).get(SETTINGS_KEY))
    except (OSError, ValueError, AttributeError):
        return None


def describe(remote):
    """``bus 1-4 on 192.168.1.20`` (the port only when it is not the usual),
    or ``the key on 192.168.1.20`` when the bus id is left to the server."""
    where = remote.host if remote.port == DEFAULT_PORT else \
        "%s:%d" % (remote.host, remote.port)
    if not remote.busid:
        return "the key on %s" % where
    return "bus %s on %s" % (remote.busid, where)


def client_path():
    """The ``usbip`` client to run inside WSL: usbipd-win's static one when it
    is installed (a WSL path), else the distro's own (empty: found on PATH)."""
    if os.path.isfile(USBIPD_WIN_CLIENT):
        p = USBIPD_WIN_CLIENT.replace("\\", "/")
        return "/mnt/" + p[0].lower() + p[2:]
    return ""


# The one script every verb runs.  Piped in as base64 (see command()): a
# command handed to wsl.exe is parsed by a shell on the way in, which eats
# $var expansions, so a script with variables cannot be passed as text.
_SCRIPT = r'''
set -u
VERB=$1; U=$2; HOST=$3; PORT=$4; BUSID=$5; TAG=${6:-}
if [ -z "$U" ] || [ ! -x "$U" ]; then U=$(command -v usbip 2>/dev/null); fi
[ -n "$U" ] || { echo "RESULT noclient"; exit 0; }
LEASES=/mnt/wsl/pad-remotekey
[ -d /mnt/wsl ] || LEASES=/run/pad-remotekey
LEASES=${PAD_REMOTEKEY_LEASES:-$LEASES}
VHCI=${PAD_VHCI_DIR:-/sys/devices/platform/vhci_hcd.0}
USBDEV=${PAD_USB_DEVICES:-/sys/bus/usb/devices}
NET=${PAD_PROC_NET:-/proc/net}
port_of() {
    "$U" port 2>/dev/null | awk -v want="$WANT" '
        /^Port [0-9]+:/ { p = $2; sub(":", "", p); p += 0 }
        index($0, "-> " want) && $NF == want { print p; exit }'
}
vhci_line() {   # the kernel's status line of vhci port $1: hub port sta spd dev sockfd busid
    cat "$VHCI"/status* 2>/dev/null | awk -v p="$1" '
        ($1 == "hs" || $1 == "ss") && $2 + 0 == p + 0 { print; exit }'
}
in_use() {      # vhci port $1 holds a device (VDEV_ST_USED)
    local l; l=$(vhci_line "$1"); set -- $l
    [ "${3:-}" = 006 ]
}
used_ports() {
    cat "$VHCI"/status* 2>/dev/null | awk '($1 == "hs" || $1 == "ss") && $3 == "006" { print $2 + 0 }'
}
key_ports() {   # vhci ports that hold a security key (0529:0001)
    local p l
    for p in $(used_ports); do
        l=$(vhci_line "$p"); set -- $l
        [ "$(cat "$USBDEV/${7:-none}/idVendor" 2>/dev/null):$(cat "$USBDEV/${7:-none}/idProduct" 2>/dev/null)" = 0529:0001 ] && echo "$p"
    done
}
linked() {      # an open USB/IP connection to HOST:PORT (the kernel's socket)
    local ip hex
    case $HOST in
        *[!0-9.]*) ip=$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{ print $1; exit }') ;;
        *) ip=$HOST ;;
    esac
    [ -n "$ip" ] || return 1
    hex=$(echo "$ip" | awk -F. '{ printf "%02X%02X%02X%02X", $4, $3, $2, $1 }'):$(printf %04X "$PORT")
    cat "$NET/tcp" "$NET/tcp6" 2>/dev/null | awk -v w="$hex" '
        $4 == "01" && length($3) >= length(w) && substr($3, length($3) - length(w) + 1) == w { f = 1 }
        END { exit !f }'
}
ours() {        # the vhci port holding this server's key, from any distro
    local rp rd l n k
    if [ -s "$REC" ]; then
        read -r rp rd < "$REC"
        l=$(vhci_line "$rp"); set -- $l
        if [ "${3:-}" = 006 ] && [ "${5:-}" = "$rd" ]; then echo "$rp"; return; fi
    fi
    n=$(port_of); [ -n "$n" ] && { echo "$n"; return; }
    # no record of it at all (attached by an older PAD, or by hand in another
    # distro): the one key attached while a connection to the server is open
    k=$(key_ports)
    if [ -n "$k" ] && [ "$(printf '%s\n' "$k" | grep -c .)" = 1 ] && linked; then
        echo "$k"
    fi
}
recorded_busid() {     # the bus of our attachment from HOST:PORT, any distro
    local r rp rd l b n=0 one=""
    for r in "$LEASES/$HOST,$PORT,"*.vhci; do
        [ -s "$r" ] || continue
        read -r rp rd < "$r"; l=$(vhci_line "$rp"); set -- $l
        if [ "${3:-}" = 006 ] && [ "${5:-}" = "$rd" ]; then
            b=${r##*,}; echo "${b%.vhci}"; return
        fi
    done
    for r in "$LEASES/$HOST,$PORT,"*; do
        [ -d "$r" ] || continue; n=$((n + 1)); one=${r##*,}
    done
    [ "$n" = 1 ] && echo "$one"
}
detach() {      # free vhci port $1; usbip's way first, then the kernel's own
    "$U" detach -p "$1" 2>&1 | grep -v 'usb.ids' | sed 's/^/usbip: /'
    for _ in 1 2 3 4 5 6; do in_use "$1" || break; sleep 0.5; done
    if in_use "$1"; then
        # usbip cannot map a port another distro attached (no record here)
        if [ -n "${PAD_VHCI_DETACH:-}" ]; then "$PAD_VHCI_DETACH" "$1"
        else echo "$1" > "$VHCI/detach" 2>/dev/null; fi
        for _ in 1 2 3 4 5 6 7 8 9 10; do in_use "$1" || break; sleep 0.5; done
    fi
    rm -f "/run/vhci_hcd/port$1" 2>/dev/null
    ! in_use "$1"
}

attached_busid() {
    # the bus id of what is attached here from HOST:PORT already
    "$U" port 2>/dev/null | awk -v pre="usbip://$HOST:$PORT/" '
        { for (i = 1; i <= NF; i++) if (index($i, pre) == 1) {
              print substr($i, length(pre) + 1); exit } }'
}
if [ -z "$BUSID" ]; then
    # no bus id: the server's one key (PAD-1416) - what is attached from it
    # already, else the only 0529:0001 it lists
    BUSID=$(attached_busid)
    [ -n "$BUSID" ] || BUSID=$(recorded_busid)
    if [ -z "$BUSID" ] && [ "$VERB" != release ]; then
        OUT=$("$U" --tcp-port "$PORT" list -r "$HOST" 2>&1); RC=$?
        KEYS=$(printf '%s\n' "$OUT" | awk '/\(0529:0001\)/ { b = $1; sub(/:$/, "", b); print b }')
        case $(printf '%s\n' "$KEYS" | grep -c .) in
            1) BUSID=$KEYS ;;
            0) if [ $RC -ne 0 ]; then echo "RESULT unreachable"; else echo "RESULT nokey"; fi
               exit 0 ;;
            *) echo "RESULT several" $KEYS; exit 0 ;;
        esac
    fi
    if [ -z "$BUSID" ]; then
        if [ -n "$(key_ports)" ] && linked; then
            echo "RESULT unsure $(key_ports | tr '\n' ' ')"; exit 0
        fi
        echo "RESULT gone"; exit 0
    fi
fi
L="$LEASES/$HOST,$PORT,$BUSID"
# PAD-1970: which vhci port our attach took, and the remote device on it.
# usbip's own record of an attachment (/run/vhci_hcd) is kept PER DISTRO,
# but the attachment itself is kernel state every distro shares, as is
# /mnt/wsl: so a release that runs in another distro than the attach finds
# it through this, never answers "gone" and leaves the key in use.
REC="$L.vhci"
WANT="usbip://$HOST:$PORT/$BUSID"

case "$VERB" in
attach)
    modprobe vhci_hcd 2>/dev/null
    N=$(ours)
    mkdir -p "$L"
    if [ -n "$N" ]; then
        # already here: ours (a lease or our record says so) or someone
        # else's, which is then kept for good - we did not attach it, we
        # never detach it
        [ -n "$(ls -A "$L" 2>/dev/null)" ] || [ -s "$REC" ] || : > "$L/external"
        : > "$L/$TAG"
        echo "RESULT borrowed $N"; exit 0
    fi
    rm -f "$L"/* "$REC" 2>/dev/null     # leases of an attachment that is gone
    BEFORE=" $(used_ports | tr '\n' ' ')"
    OUT=$("$U" --tcp-port "$PORT" attach -r "$HOST" -b "$BUSID" 2>&1); RC=$?
    printf '%s\n' "$OUT" | grep -v 'usb.ids' | sed 's/^/usbip: /'
    if [ $RC -ne 0 ]; then
        rmdir "$L" 2>/dev/null
        case "$OUT" in
            *"Device busy"*|*"busy"*|*"Busy"*) echo "RESULT busy" ;;
            *"Device not found"*|*"not found"*|*"No such"*|*"unavailable"*) echo "RESULT notexported" ;;
            *vhci*) echo "RESULT novhci" ;;
            *"tcp connect"*|*"connect"*|*"resolve"*|*"refused"*|*"timed out"*|*"unreachable"*) echo "RESULT unreachable" ;;
            *) echo "RESULT failed" ;;
        esac
        exit 0
    fi
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        N=$(port_of); [ -n "$N" ] && break
        for p in $(used_ports); do
            case "$BEFORE " in *" $p "*) ;; *) N=$p ;; esac
        done
        [ -n "$N" ] && break; sleep 0.5
    done
    if [ -n "$N" ]; then
        l=$(vhci_line "$N"); set -- $l
        echo "$N ${5:-}" > "$REC"
    fi
    : > "$L/$TAG"
    echo "RESULT attached ${N:-?}" ;;
release)
    rm -f "$L/$TAG" 2>/dev/null
    LEFT=$(ls -A "$L" 2>/dev/null | tr '\n' ' ')
    N=$(ours)
    if [ -z "$N" ]; then
        if [ -n "$(key_ports)" ] && linked; then
            # a key from this server is still attached, but which port is
            # it cannot be told (several keys): never "gone", never detach
            # a key that may be another's
            echo "RESULT unsure $(key_ports | tr '\n' ' ')"; exit 0
        fi
        rm -rf "$L" "$REC"; echo "RESULT gone"; exit 0
    fi
    if [ -n "$LEFT" ]; then echo "RESULT kept $LEFT"; exit 0; fi
    if detach "$N"; then
        rm -rf "$L" "$REC"; echo "RESULT detached $N"
    else
        # still attached: the record stays so the next try finds it
        rmdir "$L" 2>/dev/null; echo "RESULT stuck $N"
    fi ;;
probe)
    N=$(ours)
    [ -n "$N" ] && { echo "RESULT attached $N"; exit 0; }
    OUT=$("$U" --tcp-port "$PORT" list -r "$HOST" 2>&1); RC=$?
    if printf '%s\n' "$OUT" | grep -q "^ *$BUSID:"; then echo "RESULT offered"
    elif [ $RC -ne 0 ]; then echo "RESULT unreachable"
    else echo "RESULT notexported"; fi ;;
esac
'''


def command(verb, remote, tag="", client=None):
    """The bash command line for *verb* (attach / release / probe)."""
    if verb not in ("attach", "release", "probe"):
        raise ValueError(verb)
    if tag and not _TAG.match(tag):
        raise ValueError(tag)
    # re-checked here: these are the only words that reach a shell
    parse_server("%s:%d" % (remote.host, remote.port))
    parse_busid(remote.busid, True)
    b64 = base64.b64encode(_SCRIPT.encode("utf-8")).decode("ascii")
    args = [verb, client_path() if client is None else client,
            remote.host, str(remote.port), remote.busid, tag]
    return ("echo %s | base64 -d | bash -s -- %s"
            % (b64, " ".join(shlex.quote(a) for a in args)))


def _result(out):
    for line in reversed((out or "").splitlines()):
        if line.startswith("RESULT "):
            return line[7:].split()
    return ["failed"]


def _detail(out):
    return "\n".join(line[7:] for line in (out or "").splitlines()
                     if line.startswith("usbip: ")).strip()


MESSAGES = {
    "noclient": "There is no USB/IP client to reach the key server with. "
                "Install usbipd-win on this PC (it brings one along).",
    "novhci": "WSL's USB/IP driver (vhci_hcd) would not load, so a key from "
              "another PC cannot be attached here.",
    "unreachable": "The key server %(where)s is not answering. Check that "
                   "it is on, that usbipd runs there, and that TCP port "
                   "%(port)d is open to this PC.",
    "busy": "The key (%(what)s) is in use by another PC. Free it there "
            "first: only one PC can use a key at a time.",
    "notexported": "%(where)s does not offer a key on bus %(busid)s. Check "
                   "the bus ID, and share the key on the server (Windows: "
                   "usbipd bind --busid %(busid)s, Linux: usbip bind -b "
                   "%(busid)s).",
    "nokey": "%(where)s answers but offers no security key. On a JJP "
             "machine with key sharing: is the key in it? On a PC: share it "
             "there (usbipd bind).",
    "several": "%(where)s offers several security keys (bus %(detail)s). "
               "Type the bus ID of this game's key.",
    "failed": "Could not attach the key (%(what)s).",
}


def message(kind, remote, detail=""):
    where = remote.host if remote.port == DEFAULT_PORT else \
        "%s:%d" % (remote.host, remote.port)
    return MESSAGES.get(kind, MESSAGES["failed"]) % {
        "where": where, "port": remote.port, "busid": remote.busid,
        "what": describe(remote), "detail": detail}


def attach(run, remote, tag):
    """Attach *remote*'s key into WSL and take a lease on it for *tag*.

    *run(cmd)* runs a bash command as root in the app's WSL and returns its
    output (raising on failure is fine).  Returns ("attached"|"borrowed",
    vhci port).  Raises RemoteKeyError naming the fault."""
    out = run(command("attach", remote, tag))
    res = _result(out)
    if res[0] in ("attached", "borrowed"):
        return res[0], (res[1] if len(res) > 1 else "?")
    msg = message(res[0], remote, ", ".join(res[1:]))
    detail = _detail(out)
    if res[0] == "failed" and detail:
        msg += "\n" + detail
    raise RemoteKeyError(res[0], msg)


def release(run, remote, tag):
    """Give back *tag*'s lease; the key is detached only if no one else holds
    one.  Never raises.  Returns (state, detail), state one of

    ``detached`` (detail: the vhci port), ``kept`` (the other leases),
    ``gone`` (nothing from that server is attached), ``stuck`` (it would not
    detach), ``unsure`` (a key from that server is attached but which one
    cannot be told) or ``failed`` (WSL did not answer).  :func:`release_text`
    says each in words."""
    try:
        res = _result(run(command("release", remote, tag)))
    except Exception as exc:                               # noqa: BLE001
        return "failed", str(exc)
    return res[0], " ".join(res[1:])


#: who else holds the key, by lease name
_HOLDERS = {"extract": "an extract", "emulate": "the emulator",
            "external": "it was attached before PAD attached it"}


def release_text(state, detail, remote):
    """The log line for what :func:`release` answered (PAD-1970: every
    outcome is said, so a key left in use never goes unmentioned)."""
    what = describe(remote)
    if state == "detached":
        return ("Security key handed back to the key server (%s). It is "
                "free for other PCs again." % what)
    if state == "kept":
        who = ", ".join(_HOLDERS.get(t, t) for t in detail.split())             or "something else"
        return ("Security key left attached (%s): still in use (%s)."
                % (what, who))
    if state == "gone":
        return ("Security key was already detached (%s), so there was "
                "nothing to hand back." % what)
    if state == "stuck":
        return ("Security key would not detach (%s). The key server still "
                "shows it in use by this PC. Restarting WSL (wsl --shutdown) "
                "frees it." % what)
    if state == "unsure":
        return ("Security key left attached (%s): several keys are attached "
                "and PAD could not tell which one is this server's. "
                "Restarting WSL (wsl --shutdown) frees them." % what)
    return ("Could not hand the security key back (%s): WSL did not answer%s. "
            "If the key server still shows it in use by this PC, restarting "
            "WSL (wsl --shutdown) frees it."
            % (what, " (%s)" % detail if detail else ""))


def probe(run, remote):
    """"attached" (already in WSL), "offered" (the server has it free),
    "unreachable", "notexported" or "noclient"."""
    try:
        return _result(run(command("probe", remote)))[0]
    except Exception:                                      # noqa: BLE001
        return "failed"
