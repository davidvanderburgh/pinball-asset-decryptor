#!/bin/bash
# runtimearm.sh - PAD-Runtime keeps its own 32-bit ARM handler (PAD-2227).
#
#   runtimearm.sh           as root: install the boot helper, fix wsl.conf,
#                           register the handler when none is there
#   runtimearm.sh --check   as anyone: exit 0 when nothing is due, 1 when
#                           the run above would change something
#   runtimearm.sh --interop as root: only the last part below
#
# WHY. The game is a 32-bit ARM program and runs through the kernel's binfmt
# handler for it (qemu). On WSL that table belongs to the VM, is shared by
# every distro, and is EMPTY after every WSL restart. A distro with systemd
# puts qemu-arm back at its start (systemd-binfmt reading
# /usr/lib/binfmt.d/qemu-arm.conf); PAD-Runtime has no systemd, so it only
# ever ran ARM because the user's Ubuntu had been started first in the same
# VM. Started alone after a restart, the guest died at its first program:
# "chroot: failed to run command '/bin/sh': Exec format error".
#
# So PAD-Runtime does it itself, twice over:
#   * now: docker/binfmt.sh, which registers qemu-arm only when NO enabled
#     32-bit ARM entry is there (matched on the ELF magic), so it never
#     replaces anyone's handler - the Spike 1 rig's qemu-arm-pad included;
#   * at every start of the distro: the same file, installed as
#     /usr/local/sbin/pad-binfmt-arm, run by wsl.conf's [boot] command.
# And the `systemd=true` an older rig wrote into this wsl.conf goes: there is
# no systemd here to honour it (setupcheck.sh reported wslconf=0 under it).
#
# AND WSL's OWN ENTRY, WSLInterop (PAD-2636): the one that starts Windows
# programs, which play the sound and open the playfield. It is in the same
# shared table, so another distro's boot can drop it, and WSL does not put it
# back. When it is gone this registers the line WSL itself uses. Not part of the
# boot helper, so it never races WSL's own registration. A wsl.conf that says
# [interop] enabled=false is somebody's choice and is left alone.
#
# Only for PAD-Runtime, the app's own distro (ensurebuild.sh decides that by
# its /etc/pad-runtime.json). The user's own distros keep the consented
# "Set up emulator..." path in setupfix.sh.
#
# PAD_WSL_CONF, PAD_SBIN, PAD_SYSTEMD (the paths that count as a systemd) and
# binfmt.sh's PAD_BINFMT_DIR / PAD_BINFMT_CONF let the tests use fakes.
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$HERE/docker/binfmt.sh
CONF=${PAD_WSL_CONF:-/etc/wsl.conf}
SBIN=${PAD_SBIN:-/usr/local/sbin}
HELPER=$SBIN/pad-binfmt-arm
CMD="command = $HELPER"

has_systemd() {
    local x
    for x in ${PAD_SYSTEMD:-/lib/systemd/systemd /usr/lib/systemd/systemd}; do
        [ -x "$x" ] && return 0
    done
    return 1
}

# wsl.conf as it should be, on stdout. Every line is kept except, inside
# [boot], a `command =` (ours goes straight under the header instead: WSL
# runs one) and a `systemd=true` this distro cannot honour. No [boot] at
# all: one is added at the end.
wanted_conf() {
    local sd=0
    has_systemd && sd=1
    { [ -f "$CONF" ] && cat "$CONF"; } | tr -d '\r' | awk -v cmd="$CMD" -v sd="$sd" '
        /^[ \t]*\[/ {
            h = tolower($0); gsub(/[ \t]/, "", h)
            inboot = (h == "[boot]")
            print
            if (inboot && !done) { print cmd; done = 1 }
            last = $0; n++
            next
        }
        inboot && /^[ \t]*command[ \t]*=/ { next }
        inboot && !sd && tolower($0) ~ /^[ \t]*systemd[ \t]*=[ \t]*true[ \t]*$/ { next }
        { print; last = $0; n++ }
        END {
            if (!done) {
                if (n && last !~ /^[ \t]*$/) print ""
                print "[boot]"
                print cmd
            }
        }'
}

conf_due() {
    [ -f "$CONF" ] || return 0
    wanted_conf | cmp -s - "$CONF" && return 1
    return 0
}

helper_due() {
    cmp -s "$SRC" "$HELPER" && return 1
    return 0
}

# No ENABLED 32-bit ARM entry in a table that can be read. An unreadable
# table is not ours to judge here (binfmt.sh would only try to mount it).
binfmt_due() {
    local d=${PAD_BINFMT_DIR:-/proc/sys/fs/binfmt_misc} f
    [ -e "$d/status" ] || return 1
    for f in "$d"/*; do
        case "${f##*/}" in register|status|*aarch64*|*armeb*) continue ;; esac
        [ -f "$f" ] || continue
        grep -qi '^magic .*02002800$' "$f" 2>/dev/null || continue
        [ "$(head -1 "$f")" = enabled ] && return 1
    done
    return 0
}

interop_refused() {
    [ -f "$CONF" ] && tr -d '\r' < "$CONF" | awk '
        { l = tolower($0); gsub(/[ \t]/, "", l) }
        l ~ /^\[/ { on = (l == "[interop]"); next }
        on && l ~ /^enabled=false/ { no = 1 }
        END { exit !no }'
}

interop_on() {
    local d=${PAD_BINFMT_DIR:-/proc/sys/fs/binfmt_misc} f
    for f in "$d/WSLInterop-late" "$d/WSLInterop"; do
        [ -f "$f" ] && [ "$(head -1 "$f")" = enabled ] && return 0
    done
    return 1
}

interop_due() {
    [ -e "${PAD_BINFMT_DIR:-/proc/sys/fs/binfmt_misc}/status" ] || return 1
    interop_on && return 1
    interop_refused && return 1
    return 0
}

# The braces put 2>/dev/null around the open, which is what fails without root.
interop_restore() {
    local d=${PAD_BINFMT_DIR:-/proc/sys/fs/binfmt_misc}
    if [ -f "$d/WSLInterop" ]; then
        { echo 1 > "$d/WSLInterop"; } 2>/dev/null
    else
        { echo ':WSLInterop:M::MZ::/init:PF' > "$d/register"; } 2>/dev/null
    fi && { echo "interop: restored"; return 0; }
    # Registered by someone else since the look above: that is what was wanted.
    interop_on && return 0
    echo "interop: failed"
    return 1
}

if [ "${1:-}" = --check ]; then
    binfmt_due || helper_due || conf_due || interop_due || exit 0
    exit 1
fi

rc=0
if interop_due; then
    interop_restore || rc=1
fi
[ "${1:-}" = --interop ] && exit $rc
if helper_due; then
    if mkdir -p "$SBIN" && cp -f "$SRC" "$HELPER.new" &&
       chmod 755 "$HELPER.new" && mv -f "$HELPER.new" "$HELPER"; then
        echo "helper: installed ($HELPER)"
    else
        rm -f "$HELPER.new"
        echo "helper: could not install $HELPER"; rc=1
    fi
fi

if conf_due; then
    t="$CONF.pad-new"
    if wanted_conf > "$t" && chmod 644 "$t" && mv -f "$t" "$CONF"; then
        echo "wslconf: updated ($CONF)"
    else
        rm -f "$t"
        echo "wslconf: could not write $CONF"; rc=1
    fi
fi

# binfmt.sh reads the rig's exit(0) program from PAD_RIG when the table is
# not mounted; here the rig is this script's own directory.
if binfmt_due; then
    PAD_RIG=$HERE bash "$SRC" || rc=1
fi
exit $rc
