#!/bin/bash
# ensurebuild.sh - SOURCED, never run. "Is what is about to run actually built,
# and built from THESE sources?"
#
#   . "$(dirname "$0")/ensurebuild.sh"
#   pad_ensure_rootfs || exit 1
#   pad_ensure_guest_exec || exit 1
#   pad_ensure_shim
#   pad_ensure_bridge || exit 1
#
# WHY THIS IS ITS OWN FILE. The rig compiles three things - the ARM hardware
# shim (build.sh) and the GL bridge's two halves (buildbridge.sh) - and each of
# them was built ONCE, by hand, when the rig was first set up, and never looked
# at again. That was harmless while the rig and its sources were one working
# copy on one developer's disk. It stopped being harmless the moment the
# emulator SHIPPED WITH THE APP, and it failed in both possible directions
# within two releases of each other:
#
#   * the shim was PRESENT BUT OLD. An update delivered new hwshim.c to Program
#     Files while the .so that actually ran stayed whatever was built months
#     ago, so a fix could install, be believed, and not run (fixed v0.113.0).
#   * the renderer was ABSENT ENTIRELY. `buildbridge.sh` is step three of a
#     three-step setup that rootfs.sh only PRINTS as advice, so a user who
#     stopped after step two got
#
#         env: './padglhost': No such file or directory
#
#     ten seconds after Start said "Starting...", with nothing on the tab that
#     could tell them what to do about it (fixed here).
#
# Both are the same question asked about different binaries, so it is answered
# in ONE place - this rig's own rule, the one alive.sh and killgame.sh had to
# be taught after they disagreed about what a running rig is. watch.sh and
# runbridge.sh both source this, so a fix reaches the measurement path too.
#
# THE STANCE, and it is deliberately asymmetric:
#
#   MISSING and needed to run at all -> build it, and FAIL LOUDLY if that does
#     not work. There is nothing to fall back to.
#   STALE -> rebuild, but never fatally. What is already there still runs the
#     game, and refusing to start because a cross compiler is missing would
#     take the emulator away from someone whose only problem is that they
#     cannot rebuild it.
#   NEVER UNDERNEATH A LIVE RUN. The linker truncates and rewrites its output
#     in place; a running guest has hwshim.so MAPPED (SIGBUS) and a running
#     padglhost is its own text file (ETXTBSY). Two copies of the rig on one
#     machine is exactly how that arises - start from the repo, then start
#     again from the installed app.
#
# Sourced AFTER padpath.sh, which owns the source lists, the stamps and the
# digests these decisions are made from.
. "$RIG/prebuilt.sh"

#: Is a run live?  `alive.sh --total` is the rig's own definition of that and
#: the only one - killgame.sh asks it the same way rather than keeping a second
#: list.  An unreadable /proc makes alive.sh refuse rather than reassure, and an
#: unparseable answer is read as "something is running", which is the safe
#: direction for every caller here.
#:
#: RIG SLOTS: a slot >= 1 builds into its OWN upper layer, so only its own run
#: can be underneath it. Slot 0 builds into ~/spike2root, which is every slot's
#: LOWER layer - a slot that has not rebuilt hwshim.so itself is running slot
#: 0's copy - so a slot 0 build waits for every slot's run, not just its own.
_pad_run_live() {
    local n
    [ "$(bash "$RIG/alive.sh" --total 2>/dev/null)" != 0 ] && return 0
    [ "${PAD_SLOT:-0}" = 0 ] || return 1
    for n in $(seq 1 "${PAD_SLOTS_MAX:-5}"); do
        mountpoint -q "$PAD_HOME/padslots/$n/root" 2>/dev/null || continue
        [ "$(PAD_SLOT=$n bash "$RIG/alive.sh" --procs 2>/dev/null)" != 0 ] && return 0
    done
    return 1
}

#: Is <binary> the build this machine needs?  0 = no, rebuild it.
#:
#: THE DIGEST WINS WHENEVER THERE IS ONE, for the reason pad_src_hash records:
#: it is the only test that answers the same way in both directions, and the
#: rig now exists in more than one copy.  With no stamp - a rig built before
#: the stamps existed - timestamps are what is left, and they are right in the
#: common case of an edit followed by a run.  The first rebuild lays a stamp
#: down and that branch is never taken again on that machine.
#:
#: "STALE" IS NOT ONLY "THE SOURCE MOVED".  pad_src_hash folds the distro
#: release into the digest, so a WSL upgraded in place to the next LTS is
#: stale here too - which it is: these are binaries linked against the
#: libraries of a release that is gone.  Nothing else changes; the rebuild is
#: the same rebuild.  The messages therefore say "out of date" rather than
#: naming the source, because after an upgrade the source is innocent.
_pad_stale() {           # <binary> <stamp> <want-digest> <src>...
    local bin=$1 stamp=$2 want=$3 src
    shift 3
    [ -e "$bin" ] || return 0
    if [ -f "$stamp" ]; then
        [ "$(cat "$stamp" 2>/dev/null)" = "$want" ] && return 1
        return 0
    fi
    for src in "$@"; do
        [ -f "$RIG/$src" ] || continue
        [ "$RIG/$src" -nt "$bin" ] && return 0
    done
    return 1
}

#: Can this machine have <group> at all: shipped ready to run (PAD-2706), or with the
#: compiler to build it? The build scripts make the same choice in the same order.
_pad_can_get() {          # <group> <arm|native>
    pad_prebuilt_ok "$RIG/prebuilt" "$1" && return 0
    if [ "$2" = arm ]; then
        command -v arm-linux-gnueabihf-gcc >/dev/null 2>&1
    else
        _pad_cc_works
    fi
}

#: The Emulate tab's set-up list (setupcheck.sh): is a compiler wanted here? Not while
#: everything it would build is shipped ready to run.
_pad_armgcc_ok() { _pad_can_get shim arm && _pad_can_get glguest arm && _pad_can_get select arm; }
_pad_nativecc_ok() { _pad_can_get glhost native && _pad_can_get rewind native; }
_pad_make_ok() { pad_prebuilt_ok "$RIG/prebuilt" select || command -v make >/dev/null 2>&1; }

#: Run one of the rig's build scripts and republish what it said, indented.
#: Returns what the build returned; says nothing about what to do with that.
#:
#: A FAILED BUILD IS REPORTED BY ITS ERRORS, NOT BY ITS LAST EIGHT LINES.
#:
#: `tail -8` was the whole report, and it reached a user on 2026-08-07 as a bug
#: report that nobody - them, or us - could act on:
#:
#:     [build] the hardware shim is not built yet; building it
#:     [build]   476 |   VLOG("[vid] ch%d pre-arming hw ch%d: %s\n",
#:     [build]       |                                        ^~
#:     ... five more lines of the same -Wformat-truncation note ...
#:     [build]   build FAILED, and the game has no hardware without it.
#:
#: Every line of that is a WARNING about code that compiled perfectly, and those
#: eight lines are byte for byte the tail of a SUCCESSFUL build here. The three
#: `implicit declaration of function` errors that actually stopped it were never
#: printed at all.
#:
#: THAT IS STRUCTURAL, not bad luck. gcc is handed every source at once and
#: compiles ALL of them before it gives up, so the errors sit wherever the
#: broken file happened to be on the command line while the tail belongs to
#: whichever file came last - here gstvid.c, which has warned about the same
#: harmless snprintf for months. The one arrangement `tail` can never show is
#: the common one: an error early, noise after it.
#:
#: So the ERROR LINES are what is republished, first ones first - the first
#: error is the cause and the rest are usually its cascade - and the tail is
#: kept only as the fallback for a failure that matches none of these words.
#: The FULL output goes to a file that is NAMED, because the next fault will be
#: one this pattern does not know, and a user who can send that file is a user
#: whose problem can be read instead of guessed at.
_pad_build() {           # <script> [args...]
    local script=$1 out rc errs log
    shift
    out=$(bash "$RIG/$script" "$@" 2>&1); rc=$?
    if [ $rc = 0 ]; then
        printf '%s\n' "$out" | sed 's/^/[build]   /'
        return 0
    fi
    log=${TMPDIR:-/tmp}/pad-${script%.sh}.log
    printf '%s\n' "$out" > "$log" 2>/dev/null
    # gcc and ld say "error:"; ld's own failures ("cannot find -l:libc.so.6",
    # "undefined reference to") do not, and neither does the shell when the
    # build dies on a missing file, a full disk or the OOM killer.
    errs=$(printf '%s\n' "$out" | grep -E \
        'error:|undefined reference|cannot find|No such file|command not found|Permission denied|No space left|Killed|Segmentation fault' \
        | head -8)
    [ -n "$errs" ] || errs=$(printf '%s\n' "$out" | tail -8)
    printf '%s\n' "$errs" | sed 's/^/[build]   /' >&2
    [ -s "$log" ] && echo "[build]   full build output: $log" >&2
    # A MISSING HEADER WITH THE CROSS COMPILER PRESENT IS A MISSING PACKAGE,
    # not a bug in the rig (PAD-785, the first Mac to build the shim):
    #
    #     /usr/include/features-time64.h:20:10: fatal error: bits/wordsize.h:
    #     No such file or directory
    #
    # gcc-arm-linux-gnueabihf only RECOMMENDS the ARM libc headers, so any apt
    # that skips recommends (a Dockerfile's --no-install-recommends, a distro
    # configured that way) has a cross compiler on PATH and nothing for it to
    # include. -nostdlib governs the link, not the includes. Named here
    # because the error itself names a header nobody has heard of.
    if printf '%s\n' "$out" | grep -qE 'fatal error: [^ ]+\.h: No such file' \
        && [ ! -e "${PAD_ARM_INCLUDE:-/usr/arm-linux-gnueabihf/include}/stdio.h" ]
    then
        echo "[build]   the ARM C headers are not installed (Debian/Ubuntu:" >&2
        echo "[build]   apt install libc6-dev-armhf-cross)." >&2
    fi
    return $rc
}

# ---------------------------------------------------------------------------
# The ARM hardware shim
# ---------------------------------------------------------------------------
# Non-zero only when the shim is missing and cannot be built, for the same
# reason as the renderer below: `LD_PRELOAD=/lib/hwshim.so` against a file that
# is not there is a WARNING, not an error - ld.so says "cannot be preloaded:
# ignored" and runs the game with no hardware at all, which then fails as
# something else entirely.
pad_ensure_shim() {
    local so=$ROOT/lib/hwshim.so
    if [ ! -f "$so" ]; then
        # No rootfs at all is not this function's business - the run says so
        # itself, in words about the rootfs, which is the accurate news. A
        # rootfs that IS there and simply never had `build.sh` run against it
        # is the renderer's fault in a different binary, and gets the same
        # answer: build it rather than explain it.
        [ -d "$ROOT/lib" ] || return 0
        if ! _pad_can_get shim arm; then
            echo "[build] the hardware shim is not built, and there is no" >&2
            echo "[build] arm-linux-gnueabihf-gcc here to build it (on" >&2
            echo "[build] Debian/Ubuntu: apt install gcc-arm-linux-gnueabihf)." >&2
            echo "[build] Expected at: $so" >&2
            return 1
        fi
        echo "[build] the hardware shim is not in place yet; putting it there"
        _pad_build build.sh && return 0
        echo "[build]   build FAILED, and the game has no hardware without it." >&2
        return 1
    fi
    _pad_stale "$so" "$PAD_SHIM_STAMP" "$(pad_shim_hash "$RIG")" $PAD_SHIM_SRCS \
        || return 0
    if _pad_run_live; then
        echo "[build] the hardware shim is out of date, but a run is" >&2
        echo "[build] still up and the shim cannot be rewritten underneath it." >&2
        echo "[build] Stop it (killgame.sh) and start again to pick up the fix." >&2
        return 0
    fi
    if ! _pad_can_get shim arm; then
        echo "[build] the hardware shim is out of date, but there is no" >&2
        echo "[build] arm-linux-gnueabihf-gcc here to rebuild it. Running as built." >&2
        return 0
    fi
    echo "[build] the hardware shim is out of date; rebuilding"
    _pad_build build.sh \
        || echo "[build]   rebuild FAILED; running the shim already built" >&2
    return 0
}

# ---------------------------------------------------------------------------
# The boot selector (item 90)
# ---------------------------------------------------------------------------
# Called ONLY on a PAD_SELECT run - watch.sh gates the call - and there the
# stance is the shim's with one asymmetry sharpened: MISSING is FATAL. A run
# that asked for the code menu and quietly booted the primary instead would
# be the silent-fallback fault every gate in this file exists to stop, and
# unlike the shim there is nothing older to run in its place. STALE rebuilds,
# never under a live run (the binary is an ARM executable run through binfmt
# and a rewrite under it is the same SIGBUS the shim's comment describes).
#
# The build is `make install` out of codeselect/ (buildselect.sh), not a gcc
# line here, because the selector links against the card's own glibc 2.21
# with the rootfs as a hand-built sysroot - a recipe with a dozen flags that
# belongs in one Makefile, not in a shell script that copies it.

#: WHAT THAT BUILD IS DONE WITH, and the first of the two this PC has not
#: got: "<command> <package>", or nothing when both are here.
#:
#: TWO TOOLS, NOT ONE, and that is the whole of PAD-126. The sources are cross
#: compiled AND the recipe is a Makefile, so the build needs `make` every bit
#: as much as it needs the compiler - but make is not a compiler, nobody
#: thinks of it as a prerequisite, and it was named on no list this app or its
#: installers carry. A WSL that has never built anything does not have it. So
#: the gate below cleared a machine that could not build, the build started,
#: and what the user got back was the shell's own words from inside a script
#: he had never run by hand (2026-09-10):
#:
#:   [build] .../buildselect.sh: line 78: make: command not found
#:   [build] build FAILED, and a PAD_SELECT run has no menu without it.
#:
#: Asked in the order the build needs them, so the sentence names one thing to
#: install rather than a list to work through.
_pad_select_gap() {
    local pair
    pad_prebuilt_ok "$RIG/prebuilt" select && return 1
    for pair in "arm-linux-gnueabihf-gcc gcc-arm-linux-gnueabihf" "make make"
    do
        command -v "${pair%% *}" >/dev/null 2>&1 || { echo "$pair"; return 0; }
    done
    return 1
}

pad_ensure_select() {
    local bin=$PAD_SELECT_BIN gap tool pkg
    if [ ! -f "$RIG/codeselect/Makefile" ]; then
        # No sources in this copy of the rig: an installed app older than the
        # selector, or a checkout without it. What is built still runs.
        if [ -x "$bin" ]; then
            echo "[build] the boot selector's sources are not in this rig;" >&2
            echo "[build] running the selector already built" >&2
            return 0
        fi
        echo "[build] PAD_SELECT was asked for, but this rig carries no boot" >&2
        echo "[build] selector: no $RIG/codeselect/Makefile and nothing built" >&2
        echo "[build] at $bin." >&2
        return 1
    fi
    if [ ! -x "$bin" ]; then
        if gap=$(_pad_select_gap); then
            tool=${gap%% *}; pkg=${gap#* }
            echo "[build] the boot selector is not built, and there is no" >&2
            echo "[build] $tool here to build it (on" >&2
            echo "[build] Debian/Ubuntu: apt install $pkg)." >&2
            echo "[build] Expected at: $bin" >&2
            return 1
        fi
        echo "[build] the boot selector is not in place yet; putting it there"
        _pad_build buildselect.sh && return 0
        echo "[build]   build FAILED, and a PAD_SELECT run has no menu without it." >&2
        return 1
    fi
    _pad_stale "$bin" "$PAD_SELECT_STAMP" "$(pad_select_hash "$RIG")" $PAD_SELECT_SRCS \
        || return 0
    if _pad_run_live; then
        echo "[build] the boot selector is out of date, but a run is" >&2
        echo "[build] still up and it cannot be rewritten underneath it." >&2
        echo "[build] Stop it (killgame.sh) and start again to pick up the fix." >&2
        return 0
    fi
    if gap=$(_pad_select_gap); then
        tool=${gap%% *}; pkg=${gap#* }
        echo "[build] the boot selector is out of date, but there is no" >&2
        echo "[build] $tool here to rebuild it (on Debian/Ubuntu: apt" >&2
        echo "[build] install $pkg). Running as built." >&2
        return 0
    fi
    echo "[build] the boot selector is out of date; rebuilding"
    _pad_build buildselect.sh \
        || echo "[build]   rebuild FAILED; running the selector already built" >&2
    return 0
}

#: CAN THIS MACHINE BUILD A NATIVE BINARY? Asked by compiling one.
#:
#: `command -v gcc` IS THE WRONG QUESTION, and it is the wrong question in both
#: directions at once. A machine can have gcc and be unable to use it - the gcc
#: package only RECOMMENDS libc6-dev, so a slim WSL image, or one where gcc
#: arrived as somebody else's dependency, has the compiler on PATH and not one
#: header to give it. `#include <stdio.h>` is the first line of padglhost.c.
#: install_prerequisites.ps1 learned this for the JJP dongle hooks and probes
#: them by compiling; the renderer is the second thing here that is built
#: natively, and it was still asking the PATH.
#:
#: AN UNWRITABLE TEMP DIRECTORY IS NOT A MISSING COMPILER. If the probe cannot
#: even lay its own source file down it says yes on the strength of the PATH
#: rather than accusing a machine whose toolchain is fine - the same direction
#: everything else here takes when it cannot tell.
#:
#: setupcheck.sh calls THIS, so what the Emulate tab predicts before the run and
#: what the run itself decides are one function - the rule _pad_binfmt_arm is
#: already held to.
_pad_cc_works() {
    local t rc
    command -v gcc >/dev/null 2>&1 || return 1
    t=$(mktemp -d 2>/dev/null) || return 0
    if printf '#include <stdio.h>\nint main(void){return 0;}\n' \
            > "$t/probe.c" 2>/dev/null; then
        gcc -o "$t/probe" "$t/probe.c" >/dev/null 2>&1; rc=$?
    else
        rc=0
    fi
    rm -rf "$t" 2>/dev/null
    return $rc
}

# ---------------------------------------------------------------------------
# The GL bridge
# ---------------------------------------------------------------------------
# Non-zero ONLY when the native renderer is unusable, because that is the one
# case with no fallback: without padglhost there is no window, no keyboard and
# no picture, and starting the guest anyway just leaves a 140%-CPU process to
# be killed.
pad_ensure_bridge() {
    # ---- the native renderer, which is what the user's error was ----------
    if [ ! -x "$PAD_GLHOST_BIN" ]; then
        # No live-run guard here on purpose: a file that does not exist cannot
        # be mapped by anything, so there is nothing to protect and a guard
        # could only refuse to fix the very thing that is broken.
        if ! _pad_can_get glhost native; then
            echo "[build] the GL renderer is not built, and this machine cannot" >&2
            echo "[build] compile it. It is a NATIVE binary and needs gcc AND the" >&2
            echo "[build] C headers - gcc only recommends those, so having the" >&2
            echo "[build] compiler is not enough (on Debian/Ubuntu: apt install" >&2
            echo "[build] gcc libc6-dev) - and then start again." >&2
            echo "[build] Expected at: $PAD_GLHOST_BIN" >&2
            return 1
        fi
        echo "[build] the GL renderer is not built yet; putting it in place"
        if ! _pad_build buildbridge.sh --host; then
            echo "[build]   build FAILED, and nothing can render without it." >&2
            return 1
        fi
    elif _pad_stale "$PAD_GLHOST_BIN" "$PAD_GLHOST_STAMP" \
                    "$(pad_glhost_hash "$RIG")" $PAD_GLHOST_SRCS; then
        if _pad_run_live; then
            echo "[build] the GL renderer is out of date, but a run is" >&2
            echo "[build] still up and its binary cannot be rewritten underneath" >&2
            echo "[build] it. Stop it (killgame.sh) to pick up the fix." >&2
        elif ! _pad_can_get glhost native; then
            echo "[build] the GL renderer is out of date, but this" >&2
            echo "[build] machine cannot compile it (gcc + libc6-dev). Running" >&2
            echo "[build] as built." >&2
        else
            echo "[build] the GL renderer is out of date; rebuilding"
            _pad_build buildbridge.sh --host \
                || echo "[build]   rebuild FAILED; running the renderer already built" >&2
        fi
    fi

    # ---- Rewind's helper (PAD-2547): a run without it is only without Rewind
    if pad_rewind_can && _pad_can_get rewind native \
       && _pad_stale "$PAD_REWIND_BIN" "$PAD_REWIND_STAMP" \
                     "$(pad_rewind_hash "$RIG")" $PAD_REWIND_SRCS \
       && ! _pad_run_live; then
        _pad_build buildbridge.sh --rewind \
            || echo "[build] Rewind could not be built; this run is without it." >&2
    fi

    # ---- the guest half, which speaks the same protocol -------------------
    #
    # "IT IS THERE" PROVES NOTHING HERE, and this is the one place the shim's
    # reasoning does not carry across. $ROOT/usr/lib/libGLESv2.so.2 EXISTS on a
    # brand new rootfs - the rootfs is the machine's own filesystem, and that is
    # STERN'S library. buildbridge.sh replaces it with the bridge encoder. So an
    # untouched setup looks, to a bare `[ -f ]`, exactly like a finished one,
    # and the run that follows draws nothing while every check says fine.
    #
    # The stamp is the only positive evidence that OUR half is what is
    # installed, so no stamp means build it, not assume it.
    local guest=$ROOT/usr/lib/libGLESv2.so.2 why fatal=0
    [ -d "$ROOT/usr/lib" ] || return 0      # no rootfs: not this script's news
    if [ ! -f "$guest" ]; then
        # The guest links against it by name. Absent, the game does not start:
        # `libGLESv2.so.2 => not found`, which is a worse message than this one.
        why="is not there at all"; fatal=1
    elif [ ! -f "$PAD_GLGUEST_STAMP" ]; then
        why="has never been recorded as built from these sources"
    elif _pad_stale "$guest" "$PAD_GLGUEST_STAMP" "$(pad_glguest_hash "$RIG")" \
                    $PAD_GLGUEST_SRCS; then
        # padgl.h is on both source lists, so a protocol change lands here as
        # well as on the host - the two are never allowed to move apart.
        why="is out of date"
    elif ! grep -aq glTexDirectVIV "$guest" 2>/dev/null; then
        # THE STAMP CAN BE FRESH AND THE FILE STILL BE THE WRONG BACKEND.
        # buildgl.sh - the pre-bridge raster builder, still useful for
        # debugging the software rasteriser - writes glraster.c over this
        # exact file and updates NO stamp, so every check above passes while
        # the installed pad_gl_proc returns 0 for every name: eglGetProcAddress
        # answers "NO-OP (not implemented)" for the VIV upload procs, the
        # window bridge never attaches, and the game plays into a black
        # window with every other counter healthy. Measured 2026-08-10: two
        # full runs lost to exactly this before anything named it. The
        # bridge encoder EXPORTS glTexDirectVIV, so its name must appear in
        # the file; the raster build has no such string. grep -a because the
        # file is binary and this must not depend on nm being installed.
        why="is the raster backend, not the bridge (buildgl.sh installs over it)"
    else
        return 0
    fi
    if [ "$fatal" = 0 ] && _pad_run_live; then
        echo "[build] the guest GL bridge $why, but a run is still" >&2
        echo "[build] up. Stop it (killgame.sh) to pick up the fix." >&2
        return 0
    fi
    if ! _pad_can_get glguest arm; then
        echo "[build] the guest GL bridge $why, and there is no" >&2
        echo "[build] arm-linux-gnueabihf-gcc here to build it (on Debian/Ubuntu:" >&2
        echo "[build] apt install gcc-arm-linux-gnueabihf)." >&2
        [ "$fatal" = 1 ] && { echo "[build] Expected at: $guest" >&2; return 1; }
        echo "[build] Running what is installed." >&2
        return 0
    fi
    echo "[build] the guest GL bridge $why; building it"
    _pad_build buildbridge.sh --guest && return 0
    [ "$fatal" = 1 ] && {
        echo "[build]   build FAILED, and the game will not start without it." >&2
        return 1
    }
    echo "[build]   rebuild FAILED; running the bridge already built" >&2
    return 0
}

# PAD-849: A CARD WAS PICKED, AND THIS LINUX CANNOT SEE IT. "Pick a card image"
# about the card the user had picked sent them round in circles for an evening.
# WSL mounts the PC's local drives and nothing else: the app spells a network
# share (or a drive mapped to one) as /mnt/unc/<server>/<share> and mounts it
# before a root run, so what is left here is a share that would not open, or a
# drive WSL started without. Says which, and what to do; the caller exits.
pad_card_unseen() {
    echo "[$2]   $1" >&2
    # THE MAC'S CONTAINER (PAD-1109): /pad/cards is padbox.sh's mount of the
    # card's folder. macOS keeps Downloads, Desktop and Documents behind a
    # permission, and the VM's share of them is served by whoever started
    # Colima: started from Terminal without that permission, a card the app
    # opened fine read "Operation not permitted" in here.
    case $1 in
        /pad/cards/*)
            echo "[$2] cannot be opened inside the emulator's container on this Mac" >&2
            echo "[$2] (it opens fine in the app). macOS keeps Downloads, Desktop and" >&2
            echo "[$2] Documents behind a permission, and the container sees them" >&2
            echo "[$2] through whoever started Colima. Either stop Colima in Terminal" >&2
            echo "[$2] (colima stop) and let the app start it again, grant that" >&2
            echo "[$2] program access to the folder (System Settings > Privacy &" >&2
            echo "[$2] Security > Files and Folders), or copy the card to a folder" >&2
            echo "[$2] outside those three and pick it there." >&2
            return 0 ;;
    esac
    echo "[$2] cannot be opened from inside WSL, which is where the emulator" >&2
    echo "[$2] runs (it opens fine in the app, which runs on Windows)." >&2
    case $1 in
        /mnt/unc/*)
            echo "[$2] It is on a network share. Check that the share opens in" >&2
            echo "[$2] File Explorer, or copy the card to a local drive." >&2 ;;
        *)
            echo "[$2] Copy the card to a local drive (C:, D: ...) and pick it" >&2
            echo "[$2] there, or restart WSL if its drive was plugged in after" >&2
            echo "[$2] WSL started." >&2 ;;
    esac
}

# ---- THE GUEST FILESYSTEM, WHICH IS STEP ONE AND WAS NOT CHECKED EITHER -----
#
# run_game.sh chroots into $ROOT, and $ROOT is what rootfs.sh builds out of a
# card image. On a machine where somebody once ran that by hand it is simply
# there - which is every machine this rig was developed on, and no machine a
# user installs the app onto.
#
# THE SYMPTOM WAS FOUR UNRELATED ERRORS AND NO MENTION OF THE ROOTFS. macOS,
# a fresh container volume, v0.114.0:
#
#     dd: failed to open '/pad/rootfs/dump/padled': No such file or directory
#     mkfifo: cannot create fifo '/pad/rootfs/dump/audio.fifo': ...
#     FileNotFoundError: ... '/pad/rootfs/dump/padvid'
#     [watch] the renderer died on startup: open ring: No such file or directory
#
# Not one of those names the thing that is actually missing. This file's own
# header claimed "no rootfs at all is not this function's business - the run
# says so itself, in words about the rootfs", and that was simply not true: the
# run says it four times, in words about a ring, a fifo and two files.
#
# SO IT IS BUILT, not merely reported. Everything needed is already here - the
# user has chosen a card image, which is what pressing Start means, and
# rootfs.sh needs no root - and the alternative is telling someone who installed
# a GUI to run a shell script inside a container, which is not an instruction
# anybody can act on. Minutes, once, with every line of it in the log.
pad_ensure_rootfs() {
    # SCRATCH, AND REMADE EVERY RUN. dump/ holds this run's rings, fifos and
    # derived tables; it is not part of the guest image and only ever existed
    # because rootfs.sh made it on the way past. A rootfs built before a change
    # here, or one whose volume was cleared, otherwise loses every ring
    # separately and one error at a time.
    mkdir -p "$ROOT/dump" 2>/dev/null

    [ -d "$ROOT/usr/lib" ] && return 0          # already built

    _card=${PAD_CARD:-}
    if [ -n "$_card" ] && [ ! -f "$_card" ]; then
        echo "[build] There is no guest filesystem at $ROOT yet, and the card" >&2
        echo "[build] image it is built from is not there either:" >&2
        pad_card_unseen "$_card" build
        return 1
    fi
    if [ -z "$_card" ]; then
        echo "[build] There is no guest filesystem at $ROOT, and that is what" >&2
        echo "[build] the game runs inside - it is built once, from a card" >&2
        echo "[build] image, and this machine has not done it yet." >&2
        echo "[build] Pick a card image and start again and it is built for" >&2
        echo "[build] you (a few minutes, once)." >&2
        return 1
    fi
    echo "[build] FIRST RUN ON THIS MACHINE: building the guest filesystem the"
    echo "[build] game runs inside, from $_card."
    echo "[build] A few minutes, and only this once."
    if ! bash "$RIG/rootfs.sh" "$_card"; then
        echo "[build] the guest filesystem could not be built - see above" >&2
        return 1
    fi
    mkdir -p "$ROOT/dump" 2>/dev/null
    echo "[build] guest filesystem ready"
    return 0
}

# ---- AND WHETHER IT CAN RUN ANYTHING, WHICH IS A DIFFERENT QUESTION --------
#
# A guest filesystem that EXISTS is not one that RUNS, and the gap between
# those two reached a user on 2026-08-07 as a single line with nothing in it
# to act on:
#
#     chroot: failed to run command '/bin/sh': No such file or directory
#
# printed a minute after the window opened, followed by "the game never
# started". Every check the rig had passed: the directories were there, the
# shim was built, the renderer was built, the card mounted, the tables were
# derived. The one thing nobody asked was whether a program could be started
# inside the thing at all.
#
# IT IS ASKED BY DOING IT. The probe is the run's own first step - a user
# namespace, a chroot, /bin/sh - and it costs about 30 ms. Everything below it
# runs ONLY when that fails, so a healthy machine pays a fork and nothing else,
# and a broken one is told which of the four possible faults it has instead of
# waiting 60 seconds to be told the game never started.
#
# The four, all of which produce that ONE message and no other clue:
#
#   * /bin/sh does not resolve inside the rootfs - an extraction that was
#     interrupted, or one made where the WSL disk filled up. REPAIRABLE: the
#     card that was chosen to run is the same card it is built from.
#   * the ARM loader is gone, so the kernel cannot start the shell it found.
#     Same cause, same repair.
#   * the kernel has no handler for 32-bit ARM binaries. Needs root, once, and
#     WSL forgets it on restart unless systemd is enabled - so the message says
#     both how to do it now and how to make it stick.
#   * a handler that is registered WITHOUT the F flag, whose interpreter the
#     kernel then looks for INSIDE the chroot, where it is not. REPAIRABLE
#     with no root at all: put a copy of the interpreter there.

#: THE ONLY TEST THAT PROVES IT. Same namespace and same chroot as
#: run_game.sh, so a pass here means the real thing gets as far as the game.
_pad_guest_probe() {
    # `-r` (a new user namespace mapping the caller to root) is how an
    # UNPRIVILEGED user gets the chroot cap. Real root already has it and does
    # NOT want the userns: as root, `unshare -r` + `chroot` into /home fails
    # "Permission denied" (and item 13's PAD_PIVOT root run drops `-r` for the
    # same reason). So probe the way the run will actually launch - without the
    # userns when we are root, with it otherwise.
    local userns="-r"
    [ "$(id -u)" = 0 ] && userns=""
    unshare $userns -m bash -c 'chroot "$1" /bin/sh -c "exit 0"' _ "$ROOT" 2>&1
}

#: PAD-RUNTIME OWNS ITS 32-BIT ARM HANDLER (PAD-2227). The handler table is
#: the WSL VM's, shared by every distro and emptied by every WSL restart, and
#: PAD-Runtime has no systemd to put qemu-arm back. It only ever ran ARM
#: because the user's Ubuntu had been started first. runtimearm.sh registers
#: the handler (only when no 32-bit ARM entry is enabled, so nobody's is
#: replaced) and writes the wsl.conf [boot] command that does it again at
#: every start. It is the app's own distro, so this asks nobody: it runs here
#: and in setupcheck.sh, and reaches root only when something is due.
#: PAD_RUNTIME_MANIFEST lets the tests say "this is (not) PAD-Runtime".
_pad_in_runtime() {
    pad_is_wsl && [ -f "${PAD_RUNTIME_MANIFEST:-/etc/pad-runtime.json}" ]
}

#: Root without asking, as watch.sh's pad_root_noask: PAD-Runtime's rig runs
#: as pad and has no sudo, and `wsl.exe -u root` into the same distro is root
#: for any Windows user, no password, by design. PAD_ROOT_HOP (set, even
#: empty) replaces the hop, for the tests.
_pad_as_root() {
    if [ -n "${PAD_ROOT_HOP+set}" ]; then $PAD_ROOT_HOP "$@"; return; fi
    [ "$(id -u)" = 0 ] && { "$@"; return; }
    if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
        sudo -n "$@"; return
    fi
    [ -n "${WSL_DISTRO_NAME:-}" ] || return 1
    local w
    w=$(command -v wsl.exe 2>/dev/null || echo /mnt/c/Windows/System32/wsl.exe)
    [ -x "$w" ] || return 1
    # wsl.exe is a Windows program, and the handler that starts those can be
    # the very thing that is missing (PAD-2636). WSL's /init is what that
    # handler runs, so call it the way the kernel would.
    if ! pad_interop_on && [ -x /init ]; then
        timeout 120 /init "$w" "$w" -d "$WSL_DISTRO_NAME" -u root --cd / -e "$@" < /dev/null
        return
    fi
    timeout 120 "$w" -d "$WSL_DISTRO_NAME" -u root --cd / -e "$@" < /dev/null
}

pad_runtime_own_arm() {
    local out
    PAD_ARM_REGISTERED=0 PAD_ARM_BOOT=0 PAD_INTEROP_REGISTERED=0
    _pad_in_runtime || return 0
    bash "$RIG/runtimearm.sh" --check && return 0
    out=$(_pad_as_root bash "$RIG/runtimearm.sh" 2>&1 | tr -d '\r')
    case "$out" in
        *"binfmt: registered"*|*"binfmt: enabled"*)
            PAD_ARM_REGISTERED=1
            echo "[guest] PAD-Runtime had no handler for 32-bit ARM programs (WSL had restarted), so it registered its own." >&2 ;;
        *"binfmt: "*"failed"*|*"binfmt: no qemu-arm"*|*"binfmt: cannot"*|*"could not"*)
            printf '%s\n' "$out" | sed 's/^/[guest] PAD-Runtime: /' >&2 ;;
    esac
    case "$out" in
        *"wslconf: updated"*)
            PAD_ARM_BOOT=1
            echo "[guest] PAD-Runtime now registers that handler itself every time WSL starts." >&2 ;;
    esac
    case "$out" in
        *"interop: restored"*)
            PAD_INTEROP_REGISTERED=1
            echo "[guest] WSL had lost the ability to start Windows programs (sound and the playfield need it), so PAD put it back." >&2 ;;
        *"interop: failed"*)
            echo "[guest] WSL cannot start Windows programs, and PAD could not put that back." >&2 ;;
    esac
    [ -n "$out" ] || echo "[guest] PAD-Runtime could not reach root to register the 32-bit ARM handler." >&2
    return 0
}

#: The kernel's handler for 32-bit ARM binaries, if it has one. `qemu-arm` on
#: Debian and Ubuntu; anything else is matched on the ELF magic it registered
#: (e_machine 0x28 = ARM, at offset 18), because THAT is the fact and the name
#: is only a convention. aarch64 and armeb are 64-bit and big-endian and would
#: both match a sloppier test.
#:
#: A TABLE THAT CANNOT BE SEEN IS NOT AN EMPTY ONE (PAD-837). A container
#: without privileges has no binfmt_misc mounted, however many handlers the
#: server registered - and a registration made with the F flag (as Debian's
#: and Ubuntu's qemu-arm.conf do) runs ARM programs in that container all the
#: same, qemu or no qemu inside it. So when the table is not there to read,
#: the answer is got the only other way: by running a 32-bit ARM program and
#: seeing it exit 0. "exec" then stands where the table's file would.
#: PAD_BINFMT_DIR lets the tests point it at a fake table.
_pad_binfmt_arm() {
    local d=${PAD_BINFMT_DIR:-/proc/sys/fs/binfmt_misc} f
    if [ ! -e "$d/status" ]; then
        _pad_arm_runs && { echo exec; return 0; }
        return 1
    fi
    [ -f "$d/qemu-arm" ] && { printf '%s\n' "$d/qemu-arm"; return 0; }
    for f in "$d"/*; do
        case "${f##*/}" in register|status|*aarch64*|*armeb*) continue ;; esac
        [ -f "$f" ] || continue
        grep -qi '^magic .*02002800$' "$f" 2>/dev/null && {
            printf '%s\n' "$f"; return 0; }
    done
    return 1
}

#: The smallest 32-bit ARM Linux program: `mov r0,#0; mov r7,#1; svc 0`,
#: exit(0), in a 96-byte ELF (EABI5, loaded at 0x10000). Base64, because a
#: shell cannot hold the bytes any other way that every printf agrees on.
PAD_ARM_EXIT0_B64=f0VMRgEBAQAAAAAAAAAAAAIAKAABAAAAVAABADQAAAAAAAAAAAQABTQAIAABAAAAAAAAAAEAAAAAAAAAAAABAAAAAQBgAAAAYAAAAAUAAAAAEAAAAACg4wFwoOMAAADv

#: Does this kernel run 32-bit ARM programs? Asked by running one. A temp
#: directory that will not take the file (or one mounted noexec) answers no
#: rather than guessing yes: the caller then names the handler, which is the
#: likelier fault.
_pad_arm_runs() {
    local t rc=1
    t=$(mktemp -d 2>/dev/null) || return 1
    if printf '%s' "$PAD_ARM_EXIT0_B64" | base64 -d > "$t/armexit0" 2>/dev/null &&
       chmod +x "$t/armexit0" 2>/dev/null; then
        "$t/armexit0" >/dev/null 2>&1; rc=$?
    fi
    rm -rf "$t" 2>/dev/null
    return $rc
}

#: The command that would register the ARM handler ON THIS MACHINE. Ubuntu
#: 24.04 has no /usr/share/binfmts entry for it any more - systemd imports
#: /usr/lib/binfmt.d instead - so a single printed recipe is wrong on half the
#: machines that need it. Printed only, never run: registering is the one step
#: in this rig that genuinely needs root.
_pad_binfmt_advice() {
    if [ -f /usr/lib/binfmt.d/qemu-arm.conf ]; then
        echo "sudo sh -c 'cat /usr/lib/binfmt.d/qemu-arm.conf > /proc/sys/fs/binfmt_misc/register'"
    elif [ -f /usr/lib/binfmt.d/qemu-arm-static.conf ]; then
        # Arch's name for the same file (qemu-user-static-binfmt puts it
        # there); systemd-binfmt reads the directory, so the registration is
        # one restart away rather than a cat into /proc.
        echo "sudo systemctl restart systemd-binfmt.service"
    elif [ -f /usr/share/binfmts/qemu-arm ]; then
        echo "sudo update-binfmts --import qemu-arm"
    elif ! command -v apt-get >/dev/null 2>&1 &&
         command -v pacman >/dev/null 2>&1; then
        echo "sudo pacman -S --needed qemu-user-static qemu-user-static-binfmt"
    else
        # pad_apt_name: on Ubuntu 26.04 that package is qemu-user-binfmt, and
        # apt refuses the old name (PAD-139).
        echo "sudo apt install $(pad_apt_name qemu-user-static)"
    fi
}

#: What is refusing the namespace ON THIS MACHINE, and the line that lifts it.
#: Ubuntu 24.04 and later ship kernel.unprivileged_userns_clone=1 and block
#: the namespace in AppArmor instead (kernel.apparmor_restrict_unprivileged_userns),
#: so naming only the Debian knob sent a GitHub #9 user on 26.04 to a switch
#: that was already on. Printed only, never run: it is a system setting.
#: PAD_PROC_SYS lets the tests point it at a fake /proc/sys.
_pad_userns_advice() {
    local sys=${PAD_PROC_SYS:-/proc/sys} n
    if grep -qs '^1' "$sys/kernel/apparmor_restrict_unprivileged_userns"; then
        echo "AppArmor is blocking it (Ubuntu 24.04 and later). To allow it:"
        echo "  sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
        echo "and to keep it after a reboot:"
        echo "  echo kernel.apparmor_restrict_unprivileged_userns=0 | sudo tee /etc/sysctl.d/60-pad-userns.conf"
    elif grep -qs '^0' "$sys/kernel/unprivileged_userns_clone"; then
        echo "The kernel has it switched off. To allow it:"
        echo "  sudo sysctl -w kernel.unprivileged_userns_clone=1"
    elif n=$(cat "$sys/user/max_user_namespaces" 2>/dev/null) &&
         [ "$n" = 0 ]; then
        echo "user.max_user_namespaces is 0. To allow it:"
        echo "  sudo sysctl -w user.max_user_namespaces=15000"
    elif pad_is_wsl; then
        echo "On WSL, wsl --shutdown and start again."
    else
        echo "Check kernel.apparmor_restrict_unprivileged_userns (Ubuntu)"
        echo "or kernel.unprivileged_userns_clone (Debian)."
    fi
}

pad_ensure_guest_exec() {
    local out missing entry interp flags card

    pad_runtime_own_arm
    out=$(_pad_guest_probe) && return 0

    echo "[guest] the guest filesystem is there, but nothing can be STARTED" >&2
    echo "[guest] inside it, so the game would die the moment it launched:" >&2
    printf '%s\n' "$out" | sed 's/^/[guest]   /' >&2

    # unshare refused before the chroot was ever reached, so nothing below is
    # the fault and none of it would help.
    case "$out" in
        *unshare*)
            echo "[guest] That is the sandbox, not the game: this kernel will" >&2
            echo "[guest] not let an ordinary user make a namespace, and the" >&2
            echo "[guest] run needs one." >&2
            _pad_userns_advice | sed 's/^/[guest] /' >&2
            return 1 ;;
    esac

    # ---- 1. the filesystem, which is the fault that was actually reported --
    missing=$(pad_guest_missing)
    if [ -n "$missing" ]; then
        echo "[guest] $missing is not in $ROOT. The guest filesystem is" >&2
        echo "[guest] INCOMPLETE - an extraction that stopped part way, or one" >&2
        echo "[guest] made where the disk filled up. Every directory the rig" >&2
        echo "[guest] looks for is there, which is why nothing said so before." >&2
        card=${PAD_CARD:-}
        if [ -z "$card" ] || [ ! -f "$card" ]; then
            echo "[guest] Pick a card image and start again and it is rebuilt" >&2
            echo "[guest] for you (a few minutes, once)." >&2
            return 1
        fi
        echo "[guest] Rebuilding it from $card. A few minutes, and only once."
        if ! bash "$RIG/rootfs.sh" --force "$card"; then
            echo "[guest] the rebuild failed - see above." >&2
            return 1
        fi
        out=$(_pad_guest_probe) && {
            echo "[guest] the guest starts programs again; carrying on."
            return 0
        }
        printf '%s\n' "$out" | sed 's/^/[guest]   /' >&2
    fi

    # ---- 2. the kernel's ARM handler --------------------------------------
    entry=$(_pad_binfmt_arm)
    if [ -z "$entry" ]; then
        if [ ! -d /proc/sys/fs/binfmt_misc ]; then
            echo "[guest] This machine's table of binary formats is not visible" >&2
            echo "[guest] from in here, so whether 32-bit ARM can run at all" >&2
            echo "[guest] cannot be checked - and the probe above says it did" >&2
            echo "[guest] not." >&2
            return 1
        fi
        echo "[guest] This kernel has no handler registered for 32-bit ARM" >&2
        echo "[guest] binaries, and the game is one - so nothing off the" >&2
        echo "[guest] machine can run here. That handler is qemu-user-static," >&2
        echo "[guest] and on WSL it is usually installed and then FORGOTTEN:" >&2
        echo "[guest] the registration lives in the running kernel and is put" >&2
        echo "[guest] back at boot by systemd, so a distro started without" >&2
        echo "[guest] systemd loses it every time WSL restarts." >&2
        # THE BUTTON FIRST, WHERE THERE IS ONE. Everything below is what
        # "Set up emulator..." already does - it registers the handler and
        # writes the [boot] section - and on WSL the app can do it without a
        # password (setupfix.sh's header has the whole argument). Printing two
        # root commands ahead of it is how a tester ended up hand-editing WSL
        # config files on 2026-08-12, unsure which strings went in which file,
        # with the one-click version of both sitting on the tab he had just
        # pressed Start on. The commands stay, underneath, for a terminal run
        # and for anyone who would rather see what is being done.
        if [ "${IS_WSL:-0}" = 1 ]; then
            echo "[guest] In PAD: the Emulate tab now offers 'Set up emulator...'," >&2
            echo "[guest] which registers the handler AND makes it survive the next" >&2
            echo "[guest] restart. It lists what it will change before it changes it." >&2
            echo "[guest] By hand instead:" >&2
        fi
        # IN THE MAC'S BOX (PAD-884) none of that is the answer: the table is
        # the container engine's, and padbox.sh registers the handler in it
        # before every run. Reaching here means that step said why it could
        # not, a few lines up. Not on WSL: PAD-Runtime is a `docker export`
        # and keeps the image's empty /.dockerenv (PAD-2227).
        if [ -f "${PAD_DOCKERENV:-/.dockerenv}" ] && [ "${IS_WSL:-0}" != 1 ]; then
            echo "[guest] This is the Mac's container: the handler is registered" >&2
            echo "[guest] in the container engine before every run, and that step" >&2
            echo "[guest] failed - its reason is a few lines above." >&2
        elif _pad_in_runtime; then
            # no sudo here, and no systemd to honour systemd=true (PAD-2227)
            echo "[guest] Fix it from Windows:  wsl -d PAD-Runtime -u root bash $RIG/runtimearm.sh" >&2
            echo "[guest] That registers the handler now and at every WSL start." >&2
        else
            echo "[guest] Now:  $(_pad_binfmt_advice)" >&2
            if [ "${IS_WSL:-0}" = 1 ]; then
                echo "[guest] Keep: put   [boot]   and   systemd=true   in /etc/wsl.conf," >&2
                echo "[guest]       then wsl --shutdown once." >&2
            fi
        fi
        return 1
    fi
    if [ "$(head -1 "$entry" 2>/dev/null)" = disabled ]; then
        echo "[guest] The kernel's handler for 32-bit ARM binaries is" >&2
        echo "[guest] registered but DISABLED, so the game cannot start." >&2
        echo "[guest] Enable it:  sudo sh -c 'echo 1 > $entry'" >&2
        return 1
    fi

    # ---- 3. a handler whose interpreter the chroot cannot reach ------------
    #
    # Without the F ("fix binary") flag the kernel opens the interpreter by
    # PATH at exec time, and that path is resolved inside the chroot - where a
    # rootfs off a pinball machine has never heard of qemu. The kernel's ENOENT
    # then names the shell, not the interpreter, which is how this hides.
    # Copying the interpreter in needs no root and no registration change, so
    # it is done rather than explained - and then PROVED by probing again.
    flags=$(sed -n 's/^flags: *//p' "$entry")
    interp=$(sed -n 's/^interpreter *//p' "$entry")
    case "$flags" in
        *F*) ;;
        *)
            if [ -n "$interp" ] && [ -x "$interp" ] && \
               [ ! -e "$ROOT$interp" ]; then
                echo "[guest] The ARM handler is registered without the F flag," >&2
                echo "[guest] so the kernel looks for $interp" >&2
                echo "[guest] INSIDE the guest, where it is not. Putting a copy" >&2
                echo "[guest] there, which needs no root and no re-registering." >&2
                mkdir -p "$ROOT${interp%/*}" 2>/dev/null
                cp -fL "$interp" "$ROOT$interp" 2>/dev/null && \
                    chmod +x "$ROOT$interp" 2>/dev/null
                out=$(_pad_guest_probe) && {
                    echo "[guest] the guest starts programs now; carrying on."
                    return 0
                }
                printf '%s\n' "$out" | sed 's/^/[guest]   /' >&2
            fi ;;
    esac

    echo "[guest] Nothing here could repair that, so the run is stopped now" >&2
    echo "[guest] rather than after a minute of waiting for a game that has" >&2
    echo "[guest] already failed to start." >&2
    return 1
}
