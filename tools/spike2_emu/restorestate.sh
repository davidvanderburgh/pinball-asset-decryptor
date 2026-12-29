#!/bin/bash
# Restore a PAD_PIVOT guest from a checkpoint made by savestate.sh. (item 13)
#
#   wsl -u root -e bash restorestate.sh <dumpdir>
#
# Needs root. Restarts the host helpers the guest talks to (the node bus pty),
# resolves the externals savestate.sh recorded, and runs criu restore with the
# recipe criuladder.sh proved. The restored guest is detached and left running.
#
# It does NOT restart padglhost / audio / video / playfield - those reconnect
# to the guest through the file-backed rings (whose content is on disk, not in
# the checkpoint) and are watch.sh's job, not this script's. This restores the
# GUEST; the caller re-attaches the rest.

set -u
DDIR=${1:?usage: restorestate.sh <dumpdir>}
. "$(dirname "$0")/padpath.sh"
# Asked of pad_criu, never written down - see savestate.sh's copy of this note.
CRIU=${CRIU:-$(pad_criu)}
R=$ROOT

[ "$(id -u)" = 0 ] || { echo "restorestate: needs root. Use: wsl -u root -e bash $0 ..."; exit 2; }
pad_slot_use restore || exit 1   # the lease (riglock.sh): never into someone else's run
[ -x "$CRIU" ] || {
    echo "restorestate: this machine has no criu, and Ubuntu does not package one."
    echo "restorestate:   wsl -u root -e bash $RIG/getcriu.sh   (builds it, once)"
    echo "[restore] no criu here - save states need it; getcriu.sh builds one"
    exit 2
}
[ -f "$DDIR/restore.env" ] || { echo "restorestate: no restore.env in $DDIR"; exit 1; }

# --- PRE-FLIGHT: refuse a doomed slot BEFORE anything is killed ----------
# A restore that fails after PAD_RESTORE_KILL has already killed the guest
# takes the WHOLE SESSION with it - watch.sh sees no guest, tears down, and
# the windows close on a game that was fine a second ago. That has happened
# twice now (the stale-pidfile load, then David's dead-tty load), so every
# check that can be made against the SLOT alone runs here, first.
card_live() {
    [ "$1" != '@CARD@' ] && [ -d "$1" ] || return 1
    case "$(findmnt -no FSTYPE --target "$1" 2>/dev/null)" in
        fuse*) return 0 ;;
    esac
    return 1
}
# /proc/*/mountinfo OCTAL-ESCAPES space, tab and backslash in paths (\040,
# \011, \134), and savestate.sh writes those fields into restore.env VERBATIM
# - deliberately, because restore.env is itself space-separated and a raw
# space would shear the field in two. So the escapes are undone HERE, at use
# time, on every path that came through mountinfo. The Heisei card is why
# this exists (2026-08-22): "Heisei Custom Image Premium V1.raw" mounts at a
# path with spaces, the card external was recorded as ...Heisei\040Custom...,
# card_live tested that LITERAL string as a directory, and the pre-flight
# pronounced a perfectly mounted card gone - which refused every load of
# every slot of every card whose filename has a space. David's "save states
# don't work anymore" was this: the failure arrived with the card, not with
# any change to the save machinery.
# printf %b IS the inverse: mountinfo emits \040 / \011 / \134, and %b reads
# backslash + up to three octal digits - a literal backslash in a real path
# arrives here as \134, so every backslash %b sees is an escape it should eat.
unesc() { printf '%b' "$1"; }
# A tty external recorded as "(deleted)" is a save of a DEAD pty - the old
# nodebus had exited and taken the pty with it before the save was made.
# criu dumps that without complaint and then dies restoring it ("tty:
# Corrupted master peer"). Nothing can load such a slot; say so and leave
# the running game alone. (nodebus.py holds its pty now, so new sessions
# do not produce these - this catches slots from before the fix.)
if grep -q '^tty .*(deleted)' "$DDIR/restore.env"; then
    echo "[restore] this save cannot be loaded: it was taken while the game's"
    echo "[restore] node-bus tty was dead (its pty had been deleted - a save"
    echo "[restore] made after a load, on a session from before the nodebus"
    echo "[restore] hold fix). Save again on a current session."
    exit 1
fi
# THE RENDER SIZE MUST STILL BE THE ONE THE CHECKPOINT WAS TAKEN AT.
# PAD_GL_W/H sizes the guest's EGL surface, the GL ring header and every
# texture the scene is composed into, and all of that is inside the
# checkpoint - so a slot saved at one size cannot be restored into a session
# running another. This became possible on 2026-09-08, when the one-screen
# cabinets (james_bond_60th_le, star_wars_elg, jurassic_park_the_pin) began
# rendering at their own 800x480 panel instead of the backbox's 1360x768:
# every slot those three carry from before that is a 1360x768 checkpoint.
# Slots from before this check carry no `render` line and are not checked -
# on every other title the size has never moved, so there is nothing to catch.
# Refused HERE, with the live guest still playing, for the same reason as
# every other line in this pre-flight.
SLOT_RENDER=$(sed -n 's/^render \([0-9]* [0-9]*\)$/\1/p' "$DDIR/restore.env" | head -1)
if [ -n "$SLOT_RENDER" ] && [ -f "$R/dump/padgl" ]; then
    NOW_RENDER=$(od -An -tu4 -j48 -N8 "$R/dump/padgl" 2>/dev/null \
                 | tr -s ' \n' ' ' | sed 's/^ *//; s/ *$//')
    if [ -n "$NOW_RENDER" ] && [ "$NOW_RENDER" != "$SLOT_RENDER" ]; then
        echo "[restore] this save cannot be loaded into this session: it was"
        echo "[restore] taken with the game rendering at ${SLOT_RENDER% *}x${SLOT_RENDER#* },"
        echo "[restore] and this session renders at ${NOW_RENDER% *}x${NOW_RENDER#* }. That size is"
        echo "[restore] baked into the checkpoint - the guest's own drawing"
        echo "[restore] surface and every texture in it - so it cannot be"
        echo "[restore] resized on the way back in."
        echo "[restore] This cabinet's screen size was corrected in a later"
        echo "[restore] release, so slots from before it are the old size."
        echo "[restore] Save again on this session. The running game is"
        echo "[restore] untouched."
        exit 1
    fi
fi

while read -r kind a b c; do
    [ "$kind" = card ] || continue
    c=$(unesc "$c")
    if ! card_live "$c"; then
        echo "[restore] the card mount behind $b is gone ($c)."
        echo "[restore] mount it and retry:  cardmount.sh <the card image>"
        exit 1
    fi
done < "$DDIR/restore.env"

# PAD-559: a file of your edits (the app's override set) the save had bound
# over the card. It is re-bound from where it was, so it has to still be
# there - a run started without those edits has no staged set to bind from.
while read -r kind a b c; do
    [ "$kind" = bind ] || continue
    c=$(unesc "$c")
    if [ ! -e "$c" ]; then
        echo "[restore] this save was made with your edits applied, and the"
        echo "[restore] edited file behind $b is gone ($c)."
        echo "[restore] start the emulator with the same edits and load again"
        exit 1
    fi
done < "$DDIR/restore.env"
# PAD-2281: ...and be the size it was, if the game had it open. criu refuses
# another size, but only after the running game is gone.
while read -r kind a b; do
    [ "$kind" = held ] || continue
    b=$(unesc "$b")
    if [ "$(stat -c %s "$b" 2>/dev/null)" != "$a" ]; then
        echo "[restore] this save cannot be loaded: the edited file"
        echo "[restore]   $b"
        echo "[restore] is another size than when the save was made."
        echo "[restore] Save again with these edits. The running game is untouched."
        exit 1
    fi
done < "$DDIR/restore.env"
# ...and the layers of a new-files overlay (savestate.sh's `ovl`), the same way.
while read -r kind a b c; do
    [ "$kind" = ovl ] || continue
    IFS=: read -ra layers <<<"$c"
    for l in "${layers[@]}"; do
        l=$(unesc "$l")
        [ -d "$l" ] && continue
        echo "[restore] this save was made with your edits applied, and the"
        echo "[restore] new files behind $b are gone ($l)."
        echo "[restore] start the emulator with the same edits and load again"
        exit 1
    done
done < "$DDIR/restore.env"

# THE GUEST'S OWN LIBRARIES MUST STILL BE THE ONES THE SAVE WAS TAKEN
# AGAINST, and this check exists because the alternative is a wall of criu
# and a broken rootfs. criu validates every file-backed mapping by size and
# build-ID; rebuild the shim or the GL bridge - which `ensurebuild.sh` does
# by itself whenever a source changes - and EVERY existing slot silently
# stops loading. That is what happened on 2026-08-10: three slots saved at
# 07:52, 08:14 and 13:00 all died at 14:31 when the bridge was rebuilt, and
# the first anyone knew was `File usr/lib/libEGL.so.1 has bad build-ID`
# after the live guest had already been killed for the restore.
#
# Slots from before this check carry no `lib` lines and are simply not
# checked here - they still fail, but the FAILURE now explains itself (see
# the bad build-ID translation at the end of this script).
# A changed library no longer dooms a slot that carries its own copy (the
# savestate libs/ stash, 2026-08-22): the slot's build is INSTALLED back
# into the rootfs below, after any live guest is killed - never before,
# because overwriting a mapped .so under a running guest is the truncation
# horror this check was born from. Only a slot that predates the stash (or
# whose stash does not match its own recorded hash) still gets refused.
LIB_STALE=""
LIB_INSTALL=()
while read -r kind sum path; do
    [ "$kind" = lib ] || continue
    now=""
    [ -f "$R$path" ] && now=$(sha1sum "$R$path" 2>/dev/null | cut -d' ' -f1)
    [ "$now" = "$sum" ] && continue
    if [ -f "$DDIR/libs$path" ] && \
       [ "$(sha1sum "$DDIR/libs$path" 2>/dev/null | cut -d' ' -f1)" = "$sum" ]; then
        LIB_INSTALL+=("$path")
        continue
    fi
    LIB_STALE="$path"
    [ -f "$R$path" ] || LIB_STALE="$path (missing now)"
    break
done < "$DDIR/restore.env"
if [ -n "$LIB_STALE" ]; then
    echo "[restore] this save cannot be loaded on this build: the guest file"
    echo "[restore]   $LIB_STALE"
    echo "[restore] has changed since the save was taken (a rebuild of the shim"
    echo "[restore] or the GL bridge does this - ensurebuild.sh rebuilds on any"
    echo "[restore] source change). criu maps that file back by size and"
    echo "[restore] build-ID, and this slot is too old to carry its own copy"
    echo "[restore] (saves made from now on do, and survive rebuilds)."
    echo "[restore] Save again on this build. The running game is untouched."
    exit 1
fi

# This session's identity, read from the LIVE guest before it is killed -
# through its own root, because padpath's $ROOT is wrong under root's $HOME.
# Compared against the slot's copy at the end for the cross-session note.
LIVE_BOOT=""
LIVEPID=$(pad_pids -x game | head -1)
[ -n "$LIVEPID" ] && LIVE_BOOT=$(cat "/proc/$LIVEPID/root/dump/boot.id" 2>/dev/null)

# A guest already running would collide on the restored pids; refuse unless
# told to clear it (killgame is the rig's own teardown).
if [ -n "$(pad_pids -x game)" ]; then
    if [ "${PAD_RESTORE_KILL:-0}" = 1 ]; then
        # ONLY THE GUEST, never killgame.sh. killgame.sh is the rig's GLOBAL
        # teardown - it takes padglhost, the playfield, audio and video with it,
        # which would close the window you are playing in every time you loaded
        # a save. Those helpers talk to the guest through the file-backed rings
        # and reattach to the restored one, so they must stay up.
        echo "[restore] a guest is up - killing just the guest (PAD_RESTORE_KILL=1)"
        # Rewind FIRST (PAD-2547): its snapshots are copies of the game that
        # hold its files open, so the old launcher outlived the kill by over a
        # second and the dying node bus was taken for a running one below.
        pad_rewind_stop
        pad_pkill -9 -x game
        pad_pkill -9 -f '\.padqemu/game'
        pad_pkill -9 -f arm-binfmt
        sleep 1
    else
        echo "[restore] a guest (comm=game) is already running; set PAD_RESTORE_KILL=1 to replace it"
        exit 1
    fi
fi
# PAD-2281: the saved boot brings its log back, in place (watch.sh tails it).
[ -f "$DDIR/game.out" ] && cat "$DDIR/game.out" > "$R/dump/game.out"

# --- install the slot's own libraries where this build's differ -----------
# Planned by the pre-flight above, executed HERE - after the kill, before
# criu - so no live guest has the old file mapped while it is swapped, and
# the swap itself is copy-then-rename so no reader can ever see a half
# file. The build stamps are cleared so the NEXT fresh session's
# ensurebuild rebuilds the current sources instead of trusting a stamp
# that no longer describes what is on disk; THIS session runs the slot's
# build, which is exactly what the restored guest needs.
if [ "${#LIB_INSTALL[@]}" -gt 0 ]; then
    for p in "${LIB_INSTALL[@]}"; do
        tmp="$R$p.slot.$$"
        if cp -f "$DDIR/libs$p" "$tmp" 2>/dev/null && mv -f "$tmp" "$R$p"; then
            echo "[restore] installed the slot's own build of $p"
        else
            rm -f "$tmp" 2>/dev/null
            echo "[restore] could not install $p from the slot"
            exit 1
        fi
    done
    rm -f "${PAD_SHIM_STAMP:-$R/lib/hwshim.srcs}" \
          "${PAD_GLGUEST_STAMP:-$R/usr/lib/glbridge.srcs}" 2>/dev/null
    echo "[restore] NOTE: the guest's libraries now match this SLOT's build;"
    echo "[restore] the next fresh session rebuilds the current ones (build"
    echo "[restore] stamps cleared so ensurebuild notices)."
fi

# --- the node bus and a pty for the restored guest -----------------------
# The restored guest needs a pty on /dev/ttymxc1 (criu bridges the dumped one
# to whatever fd we hand it, so ANY pty works). Two cases:
#   REUSE - a node bus is already running: open ITS existing slave. Starting
#           a second nodebus would orphan the first and leak a pty.
#   START - none running: start one, exactly the design's restart-the-helpers
#           step.
# MEASURED 2026-08-08, first live windowed load: the windowed case ALWAYS
# takes START, and that is fine. run_game.sh's nodebus EOF-exits the moment
# the guest is killed (its os.read on the master breaks when the last slave
# fd closes), so by the time this runs it is already gone. The fresh pty
# satisfies criu's tty external; the recorder dying again later - the guest
# closes and reopens its tty once after restore - loses nothing, because
# nodebus only RECORDS: the game's real switch/coil traffic is SPI through
# the shim, and every ExchangeData timeout in the post-load log predates the
# save (1520 of 1520 in the pre-save bytes, zero new after restore).
NEWPTY=""
if grep -q '@PTY@' "$DDIR/restore.env"; then
    export PAD_NODEBUS_DIR="$R/dump"
    RUNNING_PTY=$(cat "$R/dump/nodebus.path" 2>/dev/null)
    if [ -n "$(pad_pids -f 'nodebus\.py')" ] && [ -n "$RUNNING_PTY" ] && [ -e "$RUNNING_PTY" ]; then
        NEWPTY=$RUNNING_PTY
        echo "[restore] reusing the running node bus pty: $NEWPTY"
    else
        rm -f "$R/dump/nodebus.path"
        # The pty must be owned by the SAME user the guest ran as, or criu
        # cannot set the tty owner on restore ("Can't setup uid ... Operation
        # not permitted"). PAD_NB_USER names that user when the restore runs as
        # root for a guest that ran as someone else (the legacy david case).
        # Detached the same way the video host restart is (bash -c '... &'),
        # and for the same measured reason: a plain background child dies
        # with the wsl.exe session that ran loadgame - SIGHUP - and now that
        # nodebus HOLDS its pty instead of exiting on EOF, that HUP was the
        # one thing still killing it and deleting the guest's tty.
        NBCMD="setsid env PAD_NODEBUS_DIR='$R/dump' \
python3 '$RIG/nodebus.py' >/dev/null 2>&1 </dev/null &"
        if [ "$(id -u)" = 0 ] && [ -n "${PAD_NB_USER:-}" ]; then
            runuser -u "$PAD_NB_USER" -- bash -c "$NBCMD"
        else
            bash -c "$NBCMD"
        fi
        for _ in $(seq 1 50); do [ -s "$R/dump/nodebus.path" ] && break; sleep 0.1; done
        NEWPTY=$(cat "$R/dump/nodebus.path" 2>/dev/null)
        [ -e "$NEWPTY" ] || { echo "[restore] node bus did not come up"; exit 1; }
        echo "[restore] node bus pty: $NEWPTY (pid $(pad_pids -f 'nodebus\.py' | tail -1))"
    fi
fi

# --- the video host: stop it BEFORE the ring is rewound ------------------
# The restored guest resumes mid-clip: its stream threads hold their consumed
# counts on their stacks and expect the padvid ring's gen/write_idx to be the
# SAVE-time values. A live session's video host has moved all of that on (and
# its serve threads write the ring), so it is stopped here, the ring is put
# back from the slot's stash below, and after a successful restore a fresh
# host is started with PAD_VID_RESUME=1 - which continues each mid-clip serve
# where the save left it instead of acking it away. Without this the guest's
# takeover check fires on the first frame ("TAKEN OVER: opened at gen N,
# channel is now at gen M"), the thread exits WITHOUT posting EOS, and the
# game holds a black/frozen background forever - David's "text but no
# background video" after the first windowed load.
# Headless runs have no video host and none is started for them.
pad_rewind_stop                 # PAD-2547: one whose game had gone; started again below
VID_RESTART=0; VID_USER=""; VID_RING="$R/dump/padvid"
# The gate is "is this a WINDOWED session", not "is a video host running":
# padglhost (the renderer) is the definition of windowed, and a load that
# follows a FAILED video-host restart finds a renderer with no host - gating
# on the host alone would leave that session frozen forever. Measured
# 2026-08-08: exactly that state, padglhost at 59.5 fps with vid 0.0 NEW/s.
if [ "${PAD_VID_RESTART:-1}" = 1 ] \
        && { [ -n "$(pad_pids -f 'padvidhost\.py')" ] || [ -n "$(pad_pids -x padglhost)" ]; }; then
    # WHOSE host is it? Match the PYTHON process, not whatever else carries
    # the script name on its command line: watch.sh launches helpers through
    # `runuser -u david -- setsid python3 padvidhost.py`, and the resident
    # runuser wrapper is a ROOT process with padvidhost.py in its cmdline -
    # `pgrep | head -1` picked exactly that on the first live load, so the
    # restart came up as root and logged to /root/padvid.log. uid via ps then
    # getent, because ps's user column truncates names longer than 8 chars.
    # No host at all -> the renderer's user is the helper user by definition
    # (watch.sh starts every helper as the same PAD_USER).
    VID_PID=""
    for p in $(pad_pids -f 'padvidhost\.py'); do
        case "$(ps -o comm= -p "$p" 2>/dev/null)" in python*) VID_PID=$p; break ;; esac
    done
    [ -z "$VID_PID" ] && VID_PID=$(pad_pids -x padglhost | head -1)
    if [ -n "$VID_PID" ]; then
        VID_UID=$(ps -o uid= -p "$VID_PID" 2>/dev/null | tr -d ' ')
        [ -n "$VID_UID" ] && VID_USER=$(getent passwd "$VID_UID" | cut -d: -f1)
        # A CARD run's video host reads clips off the card mount, not the
        # rootfs games tree, and only PAD_VID_ROOT says so (watch.sh sets it
        # at launch). Take it from the dying host itself so the resume restart
        # serves from the same tree - without this a card run resumes against
        # <rootfs>/games/<title>, which is empty, and every serve is
        # "cannot open".
        VID_ROOT_ENV=$(tr '\0' '\n' < "/proc/$VID_PID/environ" 2>/dev/null \
                       | sed -n 's/^PAD_VID_ROOT=//p' | head -1)
    fi
    VID_RESTART=1
    echo "[restore] stopping the video host (user ${VID_USER:-root}) to rewind its ring"
    pad_pkill -9 -f 'padvidhost\.py'
    sleep 0.3
fi

# --- build the restore externals from restore.env ------------------------
REST_EXT=(); INHERIT=(); TTYFD=""
# Every host mount a bind external lives on, one per line, for nsclean.
NSKEEP=$DDIR/nskeep; : > "$NSKEEP"
OVL_BASE=""
while read -r kind a b c; do
    case "$kind" in
    mnt)
        # a=key b=mountpoint c=source (@PTY@/@CARD@ resolved here; mountinfo
        # escapes undone - see unesc above)
        src=$(unesc "$c")
        [ "$src" = '@PTY@' ]  && src=$NEWPTY
        [ "$src" = '@CARD@' ] && { echo "[restore] a card mount is needed but re-mounting the card is not automated yet"; exit 1; }
        REST_EXT+=(--external "mnt[$a]:$src")
        ;;
    card)
        # a=key b=guest mountpoint c=the card's HOST path as savestate saw it.
        # USE THE LIVE MOUNT: cardmount setsids fuse2fs, so in a windowed
        # session the card outlives the guest being swapped, and the recorded
        # path is still exactly the fs the dumped mapping came from. Already
        # VERIFIED by the pre-flight above (card_live, before the guest was
        # killed); re-checked here only because the kill takes real seconds.
        # A cold load (card unmounted, e.g. after a reboot) stays manual:
        # cardmount.sh the image first, then retry.
        src=$(unesc "$c")
        if ! card_live "$src"; then
            echo "[restore] the card mount behind $b VANISHED mid-restore ($src)"
            exit 1
        fi
        REST_EXT+=(--external "mnt[$a]:$src")
        # nsclean must NOT strip the card out of the restore's namespace, or
        # criu cannot resolve the external it was just handed (the ladder's
        # rung E kept its card mount for the same reason).
        CARD_KEEP=$(findmnt -no TARGET --target "$src" 2>/dev/null)
        ;;
    bind)
        # a=key b=guest mountpoint c=the host file (PAD-559, your edits).
        # Checked by the pre-flight; its mount is kept through nsclean.
        src=$(unesc "$c")
        REST_EXT+=(--external "mnt[$a]:$src")
        findmnt -no TARGET --target "$src" 2>/dev/null >> "$NSKEEP"
        ;;
    ovl)
        # a=key b=guest mountpoint c=the overlay's layers as HOST paths
        # (PAD-559, new files of your edits). The guest's own overlay died
        # with it and its recorded lowerdirs only meant something inside its
        # namespace, so the same overlay is built HERE and bound in like any
        # other external. Its host-side mount is dropped when this script
        # ends: by then the restored guest holds its own reference.
        # On the root fs, NOT /run: nsclean unmounts every tmpfs, and the
        # overlay went with /run ("Failed to open_tree ... No such file").
        if [ -z "$OVL_BASE" ]; then
            OVL_BASE=$(mktemp -d /var/tmp/pad_ovl.XXXXXX)
            trap 'umount -l "$OVL_BASE"/* 2>/dev/null; rm -rf "$OVL_BASE"' EXIT
        fi
        mkdir -p "$OVL_BASE/$a"
        if ! mount -t overlay overlay -o "ro,lowerdir=$(unesc "$c")" "$OVL_BASE/$a"; then
            echo "[restore] could not rebuild the new-files overlay for $b"
            exit 1
        fi
        REST_EXT+=(--external "mnt[$a]:$OVL_BASE/$a")
        echo "$OVL_BASE/$a" >> "$NSKEEP"
        ;;
    tty)
        # a=old fd number  b=tty[key]  c=old slave path. The NEW slave carries
        # the fd (opened on 9 below); the OLD key names the resource in images.
        INHERIT+=(--inherit-fd "fd[9]:tty[$b]")
        TTYFD=$NEWPTY
        ;;
    groups)
        # a = the guest's supplementary gids (comma list, or "none"). Adopted
        # below so criu's restorer can SKIP setgroups - the only way to restore
        # into an unprivileged user namespace. See savestate.sh for the detail.
        GUEST_GROUPS=$a
        ;;
    fifo)
        # a=guest path. criu re-opens a named fifo by path; playaudio.sh
        # deletes it when its reader ends, which killing the guest causes.
        # Recreate it empty so the restore can proceed - the guest just goes on
        # writing PCM into it. (Hearing it again needs the audio helper
        # restarted; that is the outstanding reattach work.)
        if [ ! -p "$R$a" ]; then
            mkdir -p "$(dirname "$R$a")"
            rm -f "$R$a" 2>/dev/null
            mkfifo "$R$a" 2>/dev/null && echo "[restore] recreated the missing fifo $a"
        fi
        ;;
    ring)
        # a=guest path  b=stashed filename. criu re-opens a file-backed
        # MAP_SHARED mapping from the FILE, so it has to be there - and
        # watch.sh's teardown deletes dump/padled by design. Put back ONLY what
        # is missing: a live session's ring is newer than this snapshot and
        # clobbering it would throw away the state the helpers are using.
        # TWO EXCEPTIONS. The VIDEO RING when its host is being restarted:
        # its "newer" state belongs to the guest that was just killed, while
        # the restored guest's stream threads expect the SAVE-time
        # gen/write_idx. Rewind it to the stash so the resumed host and the
        # restored guest agree (see the video-host block above).
        # And the SWITCH RING, always. The shim merges held[]/scr_held[] by
        # LAST EDGE WINS PER ID against edge memory that lives in GUEST
        # memory - which the checkpoint restores. A fresh session's
        # dump/padsw is a NEW ZEROED FILE (watch.sh deletes it at session
        # start), so its script region is empty - and the save's session had
        # plunge.py/swpoke holding the coin door (33) and trough (66-72)
        # there. The restored guest compares its save-time memory against
        # the fresh ring and sees a phantom RELEASE EDGE on every one of
        # them: the door "opens" (the 48V DISABLED banner over every
        # cross-session load - the tester's first report, reproduced with
        # the picture oracle 2026-08-09) and trough balls "leave". tap_gen
        # and guest_t0_ms mismatch the same way. Rewinding the whole 4 KB
        # block to the stash restores exactly the state the restored guest's
        # memory is consistent with, so NO edge fires. padglhost's later
        # sw_publish rewrites only held[] (its own region, never the
        # scripts'), rebuilt from its window-open latches - door closed,
        # balls in trough - the same values the save carried, so the next
        # key event moves nothing either.
        if [ "$R$a" = "$R/dump/padsw" ] && [ -f "$R$a" ] && [ -f "$DDIR/rings/$b" ]; then
            # EXCEPT Rewind's own words (PAD-2547, padsw OFF_RW_ON to SIZE):
            # they count THIS session's rewinds and presses. Put back from the
            # save, a changed count reads as a rewind to every helper.
            RWKEEP=$(mktemp)
            dd if="$R$a" of="$RWKEEP" bs=1 skip=1120 count=40 status=none
            dd if="$DDIR/rings/$b" of="$R$a" bs=4k conv=notrunc status=none
            dd if="$RWKEEP" of="$R$a" bs=1 seek=1120 conv=notrunc status=none
            rm -f "$RWKEEP"
            echo "[restore] rewound the switch state to the save (in place)"
        elif [ "$R$a" = "$R/dump/padled" ] && [ -f "$R$a" ] && [ -f "$DDIR/rings/$b" ]; then
            # THE LED BLOCK, ALWAYS - the third rewind, and item 49 is why.
            # hwshim stamps the block's magic ONCE, at the first LED frame it
            # decodes (led_map's static one-shot); a criu-restored guest
            # already holds the mapping, so it never stamps again. A
            # cross-session load therefore inherited the fresh session's
            # ZEROED file (watch.sh recreates it at start) and wrote LED
            # frames into a header whose magic read 0 forever - the playfield
            # called a live run "no emulator" and the LED half stayed dark
            # for the rest of the run (David, 2026-08-11). The stash carries
            # the save-time block - magic, decoded/skipped counters, coil
            # counters, fade ring - which is the exact state the restored
            # guest's memory is consistent with; a same-session rewind is
            # equally right, since the guest is the block's only writer and
            # resumes from save-time counts anyway. In place like the video
            # ring: the playfield reads this file across the load.
            dd if="$DDIR/rings/$b" of="$R$a" bs=4k conv=notrunc status=none
            echo "[restore] rewound the LED block to the save (in place)"
        elif [ "$R$a" = "$R/dump/padlcd" ] && [ -f "$R$a" ] && [ -f "$DDIR/rings/$b" ]; then
            # THE LCD BLOCK, ALWAYS - same one-shot-magic reasoning as the LED
            # block above (lcd_map is the same static one-shot), item 83.
            dd if="$DDIR/rings/$b" of="$R$a" bs=4k conv=notrunc status=none
            echo "[restore] rewound the LCD block to the save (in place)"
        elif [ "$VID_RESTART" = 1 ] && [ "$R$a" = "$VID_RING" ] && [ -f "$DDIR/rings/$b" ]; then
            # IN PLACE, NEVER TRUNCATING. cp -f truncates the file to zero
            # and rewrites all 95 MB - and PADGLHOST HAS THIS RING MMAPPED
            # the whole time (its mapping across the load is the design; the
            # surviving text after a restore is that mapping working).
            # Touching a mapped page past EOF during cp's truncate window is
            # a fatal signal, and it is a race decided by whether a clip is
            # actively on screen: three verification loads won it, David's
            # first real load lost it - padglhost died mid "video upload
            # from ch1 slot0", "Segmentation fault (core dumped)" as the
            # last line of its log, and the renderer's death took the whole
            # session down (2026-08-09 09:23). dd conv=notrunc keeps the
            # inode full-size throughout; a reader can see torn bytes for
            # one tick, which the renderer tolerates, unlike a lost page.
            dd if="$DDIR/rings/$b" of="$R$a" bs=4M conv=notrunc status=none
            echo "[restore] rewound the video ring to the save (in place)"
        elif [ ! -f "$R$a" ] && [ -f "$DDIR/rings/$b" ]; then
            mkdir -p "$(dirname "$R$a")"
            cp -f "$DDIR/rings/$b" "$R$a"
            # OWNED BY THE DESKTOP USER, like watch.sh creates them: this
            # script runs as root, and a root-owned ring is exactly what once
            # had the playfield reporting "dump/padled not readable" (the
            # item 13 root/helpers split - watch.sh's own comment). The
            # rootfs owner IS that user, so ask the rootfs.
            chown --reference="$R" "$R$a" 2>/dev/null
            echo "[restore] put back the missing ring $a"
        fi
        ;;
    esac
done < "$DDIR/restore.env"

# --- the GL world journal: hand the renderer the save's world ------------
# Runs with the guest DEAD (killed above) and BEFORE criu brings the new one
# back, so the replay races nothing: the renderer drains the dead guest's
# leftover ring bytes, goes idle, sees the request, resets its GL world and
# feeds the slot's journal back through its own dispatch - names, draw-guard
# masks and min-filters rebuilt exactly as a live guest would have built
# them. Same-session loads replay too: the journal also rolls back content
# the game overwrote AFTER the save, which the graveyards alone cannot.
# The ring counters are deliberately NOT touched - the restored guest's
# reserve() adopts whatever they say, and a guest checkpointed mid-emit is
# healed by the renderer's rewind resync, same as before the journal.
#
# TWO-PHASE ack. The renderer CLAIMS the request (unlinks the req) before
# the multi-second reset+replay, then writes glreplay.ok when the world is
# rebuilt. Phase 1 waits for the claim; still unclaimed after 15 s means
# the renderer never looked (wedged, or an old build) - clean up and carry
# on, the draw guard keeps the load safe. Phase 2, once claimed, WAITS for
# the finish: proceeding under an in-flight replay would let the world
# reset race the restored guest. A finished replay always removes
# glreplay.bin, so bin-gone-without-ok means it refused the file.
GLREPLAY=0
if [ -s "$DDIR/glstate.bin" ] && [ -n "$(pad_pids -x padglhost)" ]; then
    rm -f "$R/dump/glreplay.ok"
    cp -f "$DDIR/glstate.bin" "$R/dump/glreplay.bin"
    : > "$R/dump/glreplay.req"
    CLAIMED=0
    for _ in $(seq 1 150); do
        [ -e "$R/dump/glreplay.req" ] || { CLAIMED=1; break; }
        sleep 0.1
    done
    if [ "$CLAIMED" = 1 ]; then
        for _ in $(seq 1 300); do
            [ -e "$R/dump/glreplay.ok" ] && break
            [ -e "$R/dump/glreplay.bin" ] || break
            sleep 0.1
        done
    fi
    if [ -e "$R/dump/glreplay.ok" ]; then
        GLREPLAY=1
        rm -f "$R/dump/glreplay.ok"
        echo "[restore] the renderer rebuilt the save's GL world from the journal"
    else
        rm -f "$R/dump/glreplay.req" "$R/dump/glreplay.bin" "$R/dump/glreplay.ok"
        if [ "$CLAIMED" = 1 ]; then
            echo "[restore] NOTE: the renderer took the GL journal but did not"
            echo "[restore] finish replaying it; artwork may be partial until"
            echo "[restore] the game rebuilds scenes"
        else
            echo "[restore] NOTE: the renderer did not take the GL journal (15 s);"
            echo "[restore] artwork will rebuild only as the game rebuilds scenes"
        fi
    fi
elif [ ! -s "$DDIR/glstate.bin" ]; then
    echo "[restore] this slot carries no GL journal (saved by an older build)"
fi

# --- the nsclean the restore runs inside ---------------------------------
# criu's compat mount engine umounts a copy of ITS namespace, and WSL's
# init-namespace mounts refuse a plain umount (EINVAL). So run the restore in a
# throwaway mount namespace stripped to almost nothing - keeping only what a
# restore external resolves through (/dev, /dev/pts for the pty) plus a fresh
# /proc and a re-bind of the rootfs for --root. See criuladder.sh for the full
# story of why each of these is here.
NSCLEAN=$DDIR/nsclean.sh
# The card's mountpoint (when a card external was recorded above) is kept,
# handed in through the environment rather than expanded into an awk string:
# mountinfo's $5 is OCTAL-ESCAPED (\040 for space) and an awk string literal
# would decode "\040" a second time, so escaped-vs-decoded could never match
# a spaced path like the Heisei card's. The generated script decodes each
# mountpoint in shell (space and backslash - the escapes that occur in real
# paths) and compares decoded-to-decoded; the umount gets the DECODED path
# too, which is the one the kernel knows. Before this, a spaced mountpoint's
# umount failed on the escaped name - which happened to protect the card by
# accident, two bugs cancelling.
PAD_NS_KEEP=${CARD_KEEP:-}
export PAD_NS_KEEP
# ...AND A RIG SLOT'S ROOTFS (padpath.sh, "RIG SLOTS"). Slot 0's rootfs is a
# plain directory on / and survives this sweep untouched; a slot's is an
# OVERLAY MOUNTED AT $R, and sweeping it away left the `mount --bind $R $R`
# below binding the empty mountpoint directory underneath. criu then staged
# an empty root and died on its first mountpoint - "Can't stat mountpoint
# .../dev/shm" - in both mount engines (first save-state load in rig 1,
# 2026-09-27). Kept only when it IS a mountpoint, so slot 0 is unchanged.
PAD_NS_KEEP_ROOT=
mountpoint -q "$R" 2>/dev/null && PAD_NS_KEEP_ROOT=$R
export PAD_NS_KEEP_ROOT
cat > "$NSCLEAN" <<EOF
mount --make-rprivate /
awk '\$5 != "/" && \$5 != "/proc" && \$5 != "/dev" && \$5 != "/dev/pts" { print \$5 }' \
    /proc/self/mountinfo | sort -r | while IFS= read -r mp; do
    mp=\$(printf '%b' "\$mp")
    [ -n "\$PAD_NS_KEEP" ] && [ "\$mp" = "\$PAD_NS_KEEP" ] && continue
    [ -n "\$PAD_NS_KEEP_ROOT" ] && [ "\$mp" = "\$PAD_NS_KEEP_ROOT" ] && continue
    grep -qxF -- "\$mp" "$NSKEEP" 2>/dev/null && continue
    # A MOUNT THAT A KEPT PATH LIVES UNDER STAYS TOO (PAD-2281): umount -l takes
    # everything below with it, so sweeping the data disk the rig sits on
    # (/mnt/wsl/paddata) took the rootfs away and every load there died with
    # "Unable to mount <root>: No such file or directory".
    for k in "$R" "\$PAD_NS_KEEP" "\$PAD_NS_KEEP_ROOT"; do
        case "\$k/" in "\$mp"/*) continue 2 ;; esac
    done
    while IFS= read -r k; do
        case "\$k/" in "\$mp"/*) continue 2 ;; esac
    done < "$NSKEEP"
    umount -l "\$mp" 2>/dev/null
done
umount -l /proc 2>/dev/null
mount -t proc proc /proc
mount --bind "$R" "$R"
exec "\$@"
EOF

# --- the mountpoints criu will place the externals on --------------------
# criu's mnt-v2 engine stages the guest's mount tree in /tmp/.criu.mntns.XXX
# and needs each mount's PARENT DIRECTORY to exist before it can place it:
# it binds <rootfs>/games in, then stats <that>/<title> for the card, and a
# missing directory is a hard failure -
#   Error (criu/mount-v2.c:628): Can't stat mountpoint .../mnt-.../star_wars_le
# WHY IT ONLY HAPPENS ON SOME TITLES, which is what made it look like a
# star_wars bug: an EXTRACTED title has a real, populated <rootfs>/games/<t>
# directory left over from the extraction, so the stat always succeeds. A
# PAD_CARD title (item 28) is never extracted - its /games/<title> exists
# only inside the pivot namespace run_game.sh builds at boot, and is gone
# the moment that namespace is - so at restore time there is nothing to put
# the card on. `games/godzilla_pro` exists on this disk; `games/star_wars_le`
# does not, and that is the whole difference.
# An empty directory is all criu wants: it is a MOUNTPOINT, and the card is
# mounted over it a moment later.
# CARDS ONLY, deliberately: the other externals are device NODES (/dev/null
# and friends bound in by run_game.sh) and mkdir -p on one of those would
# put a DIRECTORY where criu expects a file.
while read -r kind a b c; do
    [ "$kind" = card ] || continue
    case "$b" in /*) ;; *) continue ;; esac
    [ -d "$R$b" ] && continue
    mkdir -p "$R$b" && echo "[restore] created the mountpoint $b for the card"
done < "$DDIR/restore.env"

# fd 9 = the new pty slave, for --inherit-fd; rides plain fd inheritance
# through unshare/bash into criu.
if [ -n "$TTYFD" ]; then
    exec 9<>"$TTYFD" || { echo "[restore] could not open $TTYFD on fd 9"; exit 1; }
fi

# The mount engine. mount-v2 is the DEFAULT because a PAD_PIVOT guest launched
# as root has NO user namespace (run_game.sh drops `unshare -r` for root), and
# for that guest the COMPAT engine BUG_ON's at `pivot_root(., tmp)` while
# mount-v2 restores cleanly - measured on the real game. PAD_RESTORE_COMPAT=1
# forces the old compat engine, which is only right for the legacy case of a
# guest that kept its user namespace (mount-v2 BUG_ON'd there instead). The two
# are exact opposites, which is why this is a knob and not a guess.
COMPAT=()
[ "${PAD_RESTORE_COMPAT:-0}" = 1 ] && COMPAT=(--mntns-compat-mode)

# Adopt the guest's supplementary groups before restoring, so criu's restorer
# finds them already correct and skips the setgroups it is not allowed to make.
# Costs nothing when the guest was root (the lists match anyway).
SETPRIV=()
if [ -n "${GUEST_GROUPS:-}" ]; then
    if [ "$GUEST_GROUPS" = none ]; then
        SETPRIV=(setpriv --clear-groups)
    else
        SETPRIV=(setpriv --groups "$GUEST_GROUPS")
    fi
    echo "[restore] adopting the guest's groups: $GUEST_GROUPS"
fi

do_restore() {
    unshare -m bash "$NSCLEAN" ${SETPRIV[@]+"${SETPRIV[@]}"} \
        "$CRIU" restore -D "$DDIR" -v4 -o restore.log -d --leave-stopped \
            --pidfile "$DDIR/restored.pid" \
            --root "$R" ${COMPAT[@]+"${COMPAT[@]}"} \
            ${REST_EXT[@]+"${REST_EXT[@]}"} ${INHERIT[@]+"${INHERIT[@]}"}
}

# THE GROWING-OUTPUT RETRY. A save that left the game RUNNING (a quicksave)
# keeps writing its append-only outputs - the log (game.out) and the audio
# streams (audio.raw, audio.raw.center) - so by restore time each is bigger
# than the size criu recorded for its fd, and criu refuses it:
#   "File dump/audio.raw has bad size N (expect M)".
# criu names the exact size it wants for EACH such file (one per attempt), so
# truncate every one it names back to M - harmless, they are output streams and
# the guest just keeps appending after restore - and retry until it stops
# complaining about sizes. The error is the one authority; a stat guess is
# unreliable because the guest appends between the dump and the stat. Only ever
# truncates files criu itself names, only on this exact error, bounded.
# A slot is restored MANY times (save once, load whenever), and criu opens
# its pidfile O_EXCL - the stale one from the last load fails the whole
# restore ("Can't write pidfile: File exists"), found on the first repeat
# load of one slot: every earlier load had a fresh slot because savegame
# rm -rf's it. The pid it held is dead or being replaced either way.
rm -f "$DDIR/restored.pid"
echo "[restore] restoring...${COMPAT:+ (compat engine)}"
for _attempt in 1 2 3 4 5 6; do
    # when THIS attempt began (monotonic ms), for an older slot's clock
    # credit below - only the attempt that succeeds counts
    REST0=$(python3 -c 'import time; print(int(time.monotonic() * 1000))' 2>/dev/null)
    do_restore
    RC=$?
    { [ "$RC" = 0 ] && ! grep -aq 'Restoring FAILED' "$DDIR/restore.log"; } && break
    # truncate every growing file this attempt named; stop if it named none
    # (then it is a real failure, not a size mismatch).
    fixed=0
    while read -r path want; do
        [ -f "$R/$path" ] || continue
        # ONLY THE RIG'S OWN OUTPUT STREAMS MAY BE TRUNCATED, and this list is
        # the difference between a harmless fixup and destroying the rootfs.
        # Truncating an append-only log back to the size criu recorded costs
        # nothing - the guest just keeps appending. Truncating a PROGRAM does
        # exactly what it says: on 2026-08-10 a slot saved at 08:14 recorded
        # `usr/lib/libEGL.so.1` at 6760 bytes; the bridge was rebuilt at 14:31
        # and the file became 6972; criu said "bad size"; this loop truncated
        # THE GUEST'S EGL LIBRARY to 6760 and retried. The restore then failed
        # anyway (bad build-ID) and left a malformed .so behind that the next
        # run would have loaded, with nothing anywhere saying so.
        # A size mismatch outside dump/ is never a growing output - it means
        # the slot does not match this build - so it stops the restore here
        # and says which file, instead of "fixing" it.
        case "$path" in
        dump/*) ;;
        *)
            echo "[restore] STOPPING: criu says $path is the wrong size for"
            echo "[restore] this slot ($want expected). That file is not one of"
            echo "[restore] the game's output streams, so it will NOT be"
            echo "[restore] truncated - it means this slot was saved against a"
            echo "[restore] different build. Save again on this build."
            break 2
            ;;
        esac
        truncate -s "$want" "$R/$path" && {
            echo "[restore] $path grew since the save; truncated to $want"; fixed=1; }
    done < <(grep -aoE 'File [^ ]+ has bad size [0-9]+ \(expect [0-9]+\)' "$DDIR/restore.log" \
             | sed -E 's/^File (\S+) has bad size [0-9]+ \(expect ([0-9]+)\)/\1 \2/' | sort -u)
    [ "$fixed" = 1 ] || break
done
[ -n "$TTYFD" ] && exec 9>&-

if [ "$RC" != 0 ] || grep -aq 'Restoring FAILED' "$DDIR/restore.log"; then
    echo "[restore] FAILED (exit $RC):"
    # TRANSLATE THE TWO FAILURES THAT ARE NOT BUGS, because criu states them
    # as a build-ID or a mountpoint and the user is holding a save button.
    # Old slots carry no `lib` lines for the pre-flight above to check, so
    # this is where they get their sentence.
    if grep -aq 'has bad build-ID' "$DDIR/restore.log"; then
        echo "[restore] ---"
        echo "[restore] This slot was saved against a DIFFERENT BUILD of the"
        echo "[restore] guest's libraries: criu maps each one back by size and"
        echo "[restore] build-ID, and one of them has been rebuilt since"
        echo "[restore] ($(grep -ao 'File [^ ]* has bad build-ID' "$DDIR/restore.log" \
                           | head -1 | sed 's/^File //; s/ has bad build-ID//'))."
        echo "[restore] Any rebuild of the shim or the GL bridge does this to"
        echo "[restore] every existing slot. Save again on this build."
        echo "[restore] ---"
    fi
    if grep -aq "Can't stat mountpoint" "$DDIR/restore.log"; then
        echo "[restore] ---"
        echo "[restore] criu could not find a mountpoint to place this save's"
        echo "[restore] card mount on. This script creates them from"
        echo "[restore] restore.env before restoring, so a slot that still hits"
        echo "[restore] this was saved with a mount restore.env does not name."
        echo "[restore] ---"
    fi
    # Two views, because they miss different things: criu's own error lines,
    # then the raw tail - a BUG/abort/pie message does not say "Error", and a
    # windowed load once failed with NOTHING captured because only the Error
    # grep printed. The log itself stays in the slot ($DDIR/restore.log).
    grep -aE 'Error|BUG|Aborted' "$DDIR/restore.log" | tail -12 | sed 's/^/    /'
    echo "[restore] last lines of $DDIR/restore.log:"
    tail -20 "$DDIR/restore.log" | sed 's/^/    /'
    exit 1
fi
sleep 1
NEWPID=$(cat "$DDIR/restored.pid" 2>/dev/null)
if [ -n "$NEWPID" ] && kill -0 "$NEWPID" 2>/dev/null; then
    echo "[restore] ok - guest restored, pid $NEWPID"
else
    echo "[restore] restore reported ok but the guest is not alive"; exit 1
fi

# --- THE GAME'S CLOCK PICKS UP WHERE THE SAVE STOPPED IT (PAD-559) --------
# A Bond LE owner's save, loaded twice - once over a running game, once from
# a fresh Launch - came back and ended itself at once: GAME EXIT DISPATCH
# TIMEOUT, the game's 10 s watchdog (exit 5, PAD-200), on v1.187.5. The
# restored game's first video line said why, the same both times: "worst gap
# 10392 ms". It was woken 10.4 s after the instant it was saved in.
#
# NOT the time the slot sat on disk. criu restores the guest into a time
# namespace of its own whose monotonic offset hides that (measured: the
# restored game's /proc/PID/timens_offsets read "monotonic -24 166914377"
# after a 26.6 s save-to-load), so its clock resumes from the moment criu
# READ the clock during the dump - which is after the seize by however long
# the dump took. A big game in a busy mode takes a while to dump, and a dump
# over 10 s makes a slot whose every load trips the watchdog.
#
# So the restored game's clock is credited, through paused_ms - the switch
# ring rewind above has just put the save's own value there - with exactly
# the time IT perceives since the seize: its own monotonic now (ours plus its
# namespace's offset) less the save's `frozen_at`. hwshim takes paused_ms off
# every clock the game reads and adds it to every deadline it waits on, the
# way Pause works. The guest is still stopped (criu restored it with
# --leave-stopped), both ends of the measurement err towards a SHORTER
# credit, and a ms is taken off besides, so the game's clock steps forward a
# hair at the thaw, never backwards. Without a time namespace (an older
# criu) the offset is 0 and the gap is real time, which only means anything
# on the boot the save was made on.
#
# A SLOT FROM BEFORE THIS has no `frozen_at` - the owner's own "diamonds"
# slot is one. Its restored game is still credited, with what can be
# measured safely: how long this restore took, from the start of the criu
# attempt that worked. criu reads the clock it restores from near the END of
# the dump, so what such a game perceives is the dump's own seconds plus the
# restore's, and the restore's alone is a credit that can only fall short of
# it - the dump's seconds still show, as they always did. Then the thaw, for
# every task of the restored tree (its own pid namespace).
read -r FZ_MS FZ_BOOT <<<"$(awk '$1 == "frozen_at" {print $2, $3; exit}' "$DDIR/restore.env")"
python3 - "$R/dump/padsw" "${FZ_MS:--}" "${FZ_BOOT:--}" "$NEWPID" "$RIG" "${REST0:--}" <<'PYEOF'
import os, struct, sys, time
path, fz, fz_boot, pid, rest0 = (sys.argv[1], sys.argv[2], sys.argv[3],
                                 sys.argv[4], sys.argv[6])
sys.path.insert(0, sys.argv[5])
import padsw
off_ms = 0
own_ns = os.readlink("/proc/self/ns/time") if os.path.exists("/proc/self/ns/time") else ""
try:
    guest_ns = os.readlink("/proc/%s/ns/time" % pid)
except OSError:
    guest_ns = own_ns
own_timens = guest_ns != own_ns
if own_timens:
    with open("/proc/%s/timens_offsets" % pid) as f:
        for line in f:
            p = line.split()
            if p and p[0] == "monotonic":
                off_ms = int(p[1]) * 1000 + int(p[2]) // 1000000
now = int(time.monotonic() * 1000)
if fz != "-":
    if not own_timens and fz_boot != open("/proc/sys/kernel/random/boot_id").read().strip():
        print("[restore] NOTE: this save is from before WSL last restarted and the"
              " game is in no time namespace, so the time since it cannot be measured")
        sys.exit(0)
    ms = now + off_ms - int(fz) - 1
    said = "the game wakes %.1f s after it was saved"
elif own_timens and rest0 != "-":
    ms = now - int(rest0) - 1
    said = ("the restore took %.1f s (an older save: it does not say when the"
            " game was stopped, so only this part is skipped)")
else:
    sys.exit(0)
if ms <= 0:
    sys.exit(0)
with open(path, "r+b") as f:
    head = f.read(padsw.SIZE)
    if len(head) < padsw.SIZE or struct.unpack_from("<I", head, padsw.OFF_MAGIC)[0] != padsw.MAGIC:
        print("[restore] NOTE: no switch block to credit the game's %.1f s to" % (ms / 1000.0))
        sys.exit(0)
    total = struct.unpack_from("<I", head, padsw.OFF_PAUSED_MS)[0] + ms
    f.seek(padsw.OFF_PAUSED_MS)
    f.write(struct.pack("<I", total & 0xffffffff))
print("[restore] " + (said % (ms / 1000.0)) + "; its clock skips that, as for Pause")
PYEOF
GUEST_NS=$(readlink "/proc/$NEWPID/ns/pid" 2>/dev/null)
for d in /proc/[0-9]*; do
    [ -n "$GUEST_NS" ] && [ "$(readlink "$d/ns/pid" 2>/dev/null)" = "$GUEST_NS" ] \
        && kill -CONT "${d#/proc/}" 2>/dev/null
done
kill -CONT "$NEWPID" 2>/dev/null

# What should the picture look like?  With the journal replayed, complete:
# the renderer holds the save's whole GL world whatever session it came
# from.  Without it (old slot, old renderer, or the replay timed out), a
# cross-session load resumes fine - the draw guard keeps the renderer alive
# - but artwork exists only as new scenes are built.  Say which one this
# was; a user who was not told assumes the load half worked.
SLOT_BOOT=$(cat "$DDIR/boot.id" 2>/dev/null)
if [ "$GLREPLAY" = 1 ]; then
    echo "[restore] scene artwork restored from the save's GL journal"
elif [ -z "$SLOT_BOOT" ] || [ -z "$LIVE_BOOT" ] || [ "$SLOT_BOOT" != "$LIVE_BOOT" ]; then
    echo "[restore] NOTE: this save is from an EARLIER session and carries no"
    echo "[restore] replayable GL journal. Game state, audio and video resume;"
    echo "[restore] the scene artwork rebuilds only as the game builds new"
    echo "[restore] scenes, so the picture can be incomplete for a while."
fi

# --- restart the video host in RESUME mode (see the stop block above) -----
if [ "$VID_RESTART" = 1 ]; then
    # The title, for padvidhost's guest->host path mapping: the caller's
    # PAD_GAME (loadgame reads it from slot.meta), else the restored guest's
    # own environment.
    VGAME=${PAD_GAME:-$(tr '\0' '\n' < "/proc/$NEWPID/environ" 2>/dev/null \
                        | sed -n 's/^PAD_GAME=//p' | head -1)}
    VHOME=$(getent passwd "${VID_USER:-root}" | cut -d: -f6)
    # A RIG SLOT LOGS IN ITS OWN FOLDER, where watch.sh started this log and
    # where everything that reads it looks (tryit.sh heard, clipwatch.py). In
    # the home folder, the clips after a load were never seen (PAD-2289).
    VLOG=${VHOME:-/root}/padvid.log
    case "$R" in */padslots/*/root) VLOG=${R%/root}/padvid.log ;; esac
    # NOT watch.sh's `runuser -- setsid cmd &` shape, and the difference is
    # fatal here: runuser WAITS for its child and FORWARDS signals to it, and
    # this script - unlike watch.sh - exits immediately, so when the wsl.exe
    # invocation that ran loadgame ends, the backgrounded runuser takes the
    # session's SIGHUP and passes it straight to the host it just started.
    # Measured 2026-08-08: the restart came up, then died with "Hangup" in
    # padvid.log the moment loadgame returned; the first load's ROOT restart
    # survived only because it had no runuser in front. So the child is
    # backgrounded INSIDE a bash -c: that bash exits at once, runuser reaps
    # it and returns, and the setsid'd host belongs to nobody the teardown
    # can reach.
    VROOT_ARG=""
    [ -n "${VID_ROOT_ENV:-}" ] && VROOT_ARG="PAD_VID_ROOT='$VID_ROOT_ENV' "
    VCMD="setsid env PAD_ROOT='$R' PAD_GAME='$VGAME' ${VROOT_ARG}PAD_VID_RESUME=1 \
python3 '$RIG/padvidhost.py' '$VID_RING' >> '$VLOG' 2>&1 </dev/null &"
    if [ -n "$VID_USER" ] && [ "$VID_USER" != root ]; then
        runuser -u "$VID_USER" -- bash -c "$VCMD"
    else
        bash -c "$VCMD"
    fi
    echo "[restore] video host restarted in resume mode (game '$VGAME', log $VLOG)"
fi
pad_rewind_again
# PAD-2616: the app's drawn room follows a loaded state of a run that has PAD's code
[ -f "$RIG/rig_room.sh" ] && . "$RIG/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }; room_again "$R" "$R/dump/mode.log"
