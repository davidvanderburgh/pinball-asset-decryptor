#!/bin/bash
# Make the purple Sentinel HL key usable by a game running in the jail.
#
# WHY THIS SCRIPT EXISTS.  The JJP game binary is wrapped by Sentinel LDK
# Envelope: 7,086 of its 8,566 functions are CIPHERTEXT at rest, each fronted by
# a 5-byte `call` into a decrypt-and-tail-jump trampoline.  The dongle does not
# answer a yes/no question - it supplies the AES key that decrypts the code.
# That is why there is no stub, no patch and no LD_PRELOAD defeat, and why this
# script is a hard prerequisite rather than a convenience.  Without it the game
# prints exactly:  Sentinel LDK Protection System: Sentinel key not found (H0007)
# and exits 1, which is rungame.sh's "dongle missing" case.
#
# THE PART THAT IS NOT OBVIOUS.  On a real machine udev does two things when the
# key is plugged in (/etc/udev/rules.d/80-hasp.rules):
#     SYMLINK+="aks/hasp/%k"      -> /dev/aks/hasp/<kernel>
#     RUN+="aksusbd_x86_64 -c $root/aks/hasp/$kernel"
# WSL runs no udev, so BOTH have to be done by hand.  Starting the daemons alone
# is not enough - the key must be REGISTERED with aksusbd or hasplmd never sees
# it and the game still H0007s.  That was the whole difference between a failed
# and a successful boot on 2026-08-19.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"

[ "$(id -u)" = "0" ] || { echo "dongle.sh: must run as root (wsl -u root)" >&2; exit 2; }

VID=${JJP_HASP_VIDPID%%:*}
PID=${JJP_HASP_VIDPID##*:}

# 1. Find the key in sysfs, exactly as udev's ATTRS match would.
#
# POLL for it, do not check once.  `usbipd attach` on the Windows side is
# ASYNCHRONOUS: it returns before WSL has finished enumerating the USB device,
# so a single check right after an attach reliably misses a key that is about
# to appear a second or two later - which is exactly how a Start with the key
# plugged in failed with "NO KEY".  Wait up to JJP_KEY_WAIT seconds.
# Every attached key (PAD-2071): rig slots run two titles at once, each opened
# by its own key, so each one is linked and registered.  KDEV/USBNODE name the
# first, as before.
KEYS=""
find_key() {
    KDEV=""; USBNODE=""; KEYS=""
    local d
    for d in /sys/bus/usb/devices/*; do
        [ -f "$d/idVendor" ] || continue
        [ "$(cat "$d/idVendor")" = "$VID" ] || continue
        [ "$(cat "$d/idProduct")" = "$PID" ] || continue
        KEYS="$KEYS $(basename "$d")"
        [ -n "$KDEV" ] && continue
        KDEV=$(basename "$d")
        USBNODE=$(printf "/dev/bus/usb/%03d/%03d" "$(cat "$d/busnum")" "$(cat "$d/devnum")")
    done
    [ -n "$KDEV" ]
}
key_node() {
    printf "/dev/bus/usb/%03d/%03d" "$(cat "/sys/bus/usb/devices/$1/busnum")" "$(cat "/sys/bus/usb/devices/$1/devnum")"
}

KDEV=""; USBNODE=""
for _ in $(seq 1 "${JJP_KEY_WAIT:-15}"); do
    find_key && break
    sleep 1
done
if [ -z "$KDEV" ]; then
    echo "NO KEY: Sentinel $JJP_HASP_VIDPID did not appear inside WSL." >&2
    echo "  Plug the purple JJP key into this PC, then on Windows:" >&2
    echo "    usbipd attach --wsl --hardware-id $JJP_HASP_VIDPID" >&2
    echo "  (usbipd needs a WSL session already running, or it errors with" >&2
    echo "   'There is no WSL 2 distribution running'.)" >&2
    exit 3
fi
# 2. The symlink udev would have made.
mkdir -p /dev/aks/hasp
for k in $KEYS; do
    n=$(key_node "$k")
    echo "key: kernel=$k node=$n"
    chmod 664 "$n" 2>/dev/null
    ln -sf "$n" "/dev/aks/hasp/$k"
done

mountpoint -q "$JJP_JAIL" || { echo "dongle.sh: jail not mounted; run jail.sh first" >&2; exit 4; }

# A rig slot gets licence daemons of its own (PAD-2071; padpath.sh says why):
# chrooted in the slot's jail, in the slot's own network namespace, with one
# key - the first attached key no other slot holds and this run has not
# already seen the game refuse (watch.sh moves on to the next key after a
# KEY NOT ACCEPTED).
if [ "${JJP_SLOT:-0}" != "0" ]; then
    jjp_lm_stop
    # Daemons in the normal network namespace (rig 0's, or ones a killed run
    # left behind) hold every key they were told about, and a second aksusbd on
    # the same key makes the game stop before it draws anything (exit 255, seen
    # on the rig).  Idle ones go; under a live rig 0 game the slot must wait.
    if [ -n "$(jjp_host_lm_pids)" ]; then
        if jjp_other_games | xargs -r -I{} readlink /proc/{}/root | grep -qx /var/tmp/jjp_run; then
            echo "RIG 0 HOLDS THE KEYS: its JJP game runs on licence daemons that hold every attached key." >&2
            echo "  Stop the game on rig 0, or run this title on another rig slot beside a slot game." >&2
            exit 3
        fi
        kill -9 $(jjp_host_lm_pids) 2>/dev/null; sleep 1
        echo "stopped the idle licence daemons rig 0 left up (they held every key)"
    fi
    OWNED=" $(jjp_lm_owned_keys | tr '\n' ' ') "
    TRIED=" $(cat "$JJP_SLOT_DIR/lm.tried" 2>/dev/null | tr '\n' ' ') "
    KEY=""
    for k in $KEYS; do
        case "$OWNED$TRIED" in *" $k "*) continue ;; esac
        KEY=$k; break
    done
    if [ -z "$KEY" ]; then
        if [ -n "$(echo "$TRIED" | tr -d ' ')" ]; then
            echo "NO KEY OPENS THIS TITLE: the game refused every free key ($(echo $TRIED))." >&2
            echo "  Attach this title's key too, then start the rig again." >&2
        else
            echo "NO FREE KEY: every attached key is in use by another JJP rig slot." >&2
            echo "  Attach this title's key too, or wait for that run to end." >&2
        fi
        exit 3
    fi
    NS=/run/netns/$(jjp_lm_ns)
    ip netns add "$(jjp_lm_ns)" && ip -n "$(jjp_lm_ns)" link set lo up ||
        { echo "dongle.sh: could not make the slot's network namespace" >&2; exit 5; }
    # A private mount namespace too, so the daemons' /dev/aks shows this key
    # only; it lives as long as they do.
    nsenter --net="$NS" unshare -m --propagation private sh -c '
        J=$1; K=$2; N=$3; A=$4; H=$5
        mount -t tmpfs -o mode=0755,size=64k padlm "$J/dev/aks" || exit 5
        mkdir -p "$J/dev/aks/hasp" && ln -s "$N" "$J/dev/aks/hasp/$K"
        # aksusbd also finds keys by itself under /dev/bus/usb, and two of them
        # on one key stop the game (exit 255 with both keys attached, on the
        # rig): this one sees its own key and no other.
        mount -t tmpfs -o mode=0755,size=64k padusb "$J/dev/bus/usb" &&
            mkdir -p "$J${N%/*}" && : > "$J$N" && mount --bind "$N" "$J$N" || exit 5
        chroot "$J" "$A" || exit 5
        sleep 2
        chroot "$J" "$A" -c "/dev/aks/hasp/$K" || echo "warning: key $K registration returned non-zero"
        sleep 1
        chroot "$J" "$H" -s || exit 6' sh "$JJP_JAIL" "$KEY" "$(key_node "$KEY")" "$JJP_AKSUSBD" "$JJP_HASPLMD"
    rc=$?
    [ "$rc" = 0 ] || { echo "licence daemons failed to start for rig $JJP_SLOT" >&2; jjp_lm_stop; exit "$rc"; }
    echo "$KEY" > "$JJP_SLOT_DIR/lm.key"
    READY=0
    for i in $(seq 1 "${JJP_DAEMON_TIMEOUT:-15}"); do
        sleep 1
        if nsenter --net="$NS" bash -c 'echo > /dev/tcp/127.0.0.1/1947' 2>/dev/null; then
            READY=1; echo "hasplmd ready after ${i}s"; break
        fi
    done
    [ "$READY" = "1" ] || echo "warning: rig $JJP_SLOT's licence daemon never answered - the game will probably H0007"
    [ "$READY" = "1" ] && nsenter --net="$NS" bash -c "$(declare -f jjp_key_ids jjp_say_key_ids); jjp_say_key_ids"
    echo "rig $JJP_SLOT: key $KEY, on its own licence daemons"
    exit 0
fi

# Rig 0's daemons see every key under /dev/bus/usb, a slot's key too, and a
# second aksusbd on a slot's key stops that slot's game.  So not while a rig
# slot holds one.
if [ -n "$(jjp_lm_owned_keys)" ]; then
    echo "A RIG SLOT HOLDS A KEY: its JJP game has the key on licence daemons of its own." >&2
    echo "  Stop the slot games first, or run this title on a free rig slot." >&2
    exit 3
fi

# 3. Daemons, INSIDE the jail - they need the image's own glibc/libs, and the
#    jail already has /dev/bus/usb bind-mounted so they still reach the key.
#    Only those in this (the normal) network namespace: a rig slot's own
#    daemons are not ours to kill.
kill -9 $(jjp_host_lm_pids) 2>/dev/null
for _ in $(seq 10); do [ -z "$(jjp_host_lm_pids)" ] && break; sleep 0.1; done
chroot "$JJP_JAIL" "$JJP_AKSUSBD" || { echo "aksusbd failed to start" >&2; exit 5; }
sleep 2
# The udev RUN+= line.  Without this the daemon never learns about the key.
for k in $KEYS; do
    chroot "$JJP_JAIL" "$JJP_AKSUSBD" -c "/dev/aks/hasp/$k" || echo "warning: key $k registration returned non-zero"
done
sleep 1
chroot "$JJP_JAIL" "$JJP_HASPLMD" -s || { echo "hasplmd failed to start" >&2; exit 6; }

# 4. hasplmd listens on 1947; the game reaches it over localhost.
READY=0
for i in $(seq 1 "$((${JJP_DAEMON_TIMEOUT:-15} * 10))"); do
    sleep 0.1
    if bash -c 'echo > /dev/tcp/127.0.0.1/1947' 2>/dev/null; then READY=1; echo "hasplmd ready after $((i / 10)).$((i % 10))s"; break; fi
done
[ "$READY" = "1" ] || echo "warning: port 1947 never answered - the game will probably H0007"
[ "$READY" = "1" ] && jjp_say_key_ids

A=$(pgrep -c -x aksusbd_x86_64 2>/dev/null); H=$(pgrep -c -x hasplmd_x86_64 2>/dev/null)
echo "aksusbd=${A:-0} hasplmd=${H:-0}"
