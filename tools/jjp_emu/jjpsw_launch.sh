#!/bin/bash
# Open the switch/LED matrix beside a running game - or, on a multi-boot image,
# beside its boot menu, before any game exists.
#
#   jjpsw_launch.sh               after the game step (watch.sh): read the live
#                                 device tables and open the matrix onto them
#   jjpsw_launch.sh --menu        before the game step, a multi-boot image: open
#                                 it NOW, so the flippers and Start (the menu's
#                                 only controls) have keys while the menu is up
#   jjpsw_launch.sh --await-game  detached, while the menu is up: once the game
#                                 runs, read its tables, and reopen a
#                                 cabinet-only matrix onto them
#   jjpsw_launch.sh --dump-only   a hidden run (PAD_HIDDEN=1): refresh the
#                                 device dump, open nothing
#
# Runs as the DESKTOP USER, not root, even though the rest of the rig is root:
# the UI is a Tk window and needs that user's WSLg session.  The shared block
# is created by root (the CUSE daemons), so it is chmod'd 0666 for exactly this
# hand-off.
#
# Also refreshes the device dump first.  Every device object is zeroed in the
# ELF and filled by constructors, so names, positions and frame addressing only
# exist while a game is running - a stale dump from a previous title would
# draw the wrong playfield.
#
# WHY A MENU MATRIX (item 118, David 2026-09-13: "the emulator did not hand over
# control of the flipper buttons during the boot menu" and "the virtual
# playfield is not showing up").  A multi-boot run sits in its menu with no game
# process, and this script refused outright without one - so the matrix, and
# with it every key the cabinet has, never opened until the countdown had
# already booted the default.  Both images of a multi-boot install run the SAME
# game binary (mkjjpmulti.py refuses any other pair), so this title's saved
# tables are exactly right before the game starts; with none saved yet, the
# three switches the menu reads are enough until the game is up.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "switches" || exit 75

DUMP=${JJP_DEVICES_JSON:-/var/tmp/jjp_devices.json}
# One full device file per title (PAD-1924): every switch, coil, LED, stepper,
# servo and motor, found with or without the binary's symbols.
DEVICES_DIR=${JJP_DEVICES_DIR:-/var/tmp/jjp_dump}
CAB=${JJP_CABINET_JSON:-/var/tmp/jjp_devices_cabinet.json}
# Which tables the open matrix was started from: full / cached / cabinet.
MODE_FILE=${JJP_MATRIX_MODE_FILE:-/var/tmp/jjp_matrix_mode}
MODE=${1:-}
# The playfield photo comes out of whichever game is MOUNTED, not from a
# checked-in file: a hard-coded wonka_pf_image.png drew a Wonka playfield for
# every title.  Cached per image so it is decrypted once.
PF=${JJP_PF_PNG:-$JJP_BASE/pf_image.png}
if [ "$MODE" != "--await-game" ] && [ ! -s "$PF" ]; then
    python3 "$HERE/pfimage.py" --root "$JJP_ROOT" --out "$PF" || {
        echo "jjpsw_launch.sh: no playfield image for this title - the matrix" >&2
        echo "  will still show the grid, just without the photo." >&2
        PF=""
    }
fi
[ -s "$PF" ] || PF=""
USER_NAME=${JJP_DESKTOP_USER:-$(getent passwd 1000 | cut -d: -f1)}

# The switch/lamp tables are filled by the game's constructors a few seconds
# AFTER it starts, so a dump taken the instant the window appears is half-empty:
# names read "not used", no lamps are placed, and calibration fails (which makes
# the matrix UI show every switch as "not used" and zero LEDs).  Retry until the
# dump is populated - calibration succeeding, or a real switch-name count - then
# use whatever we have.  Read-only, so retrying costs nothing but time.
dump_ok() {
    python3 - "$1" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)
if d.get('cabinet_only'):
    sys.exit(1)
cal = d.get('calibration', {}).get('ok')
named = sum(1 for s in d.get('switches', [])
            if (s.get('name') or '') not in ('', 'not used'))
sys.exit(0 if (cal or named >= 60) else 1)
PY
}

# Is this dump THIS game's, or the last one's?
#
# The dump file is one fixed path reused by every title, so a read that fails
# leaves the PREVIOUS game's tables sitting there looking perfectly valid.  That
# is how a Guns N' Roses run came up showing Wonka's switches - gobstopper
# targets and a 6-ball trough on a GnR playfield - which is worse than showing
# nothing, because every name, number and frame address in it is a confident
# lie about the machine that is actually running.
#
# swdump records the ELF it read, which carries the title, so the check is exact
# and needs nothing new written.
dump_is_this_title() {
    python3 - "$1" "$2" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)
want = ('/%s/' % sys.argv[2])
sys.exit(0 if want in (d.get('elf') or '') else 1)
PY
}

matrix_count() {
    local n
    n=$(jjp_slot_pgrep 'jjpsw\.py|jjppf\.py' | wc -l)
    echo "${n:-0}"
}

# Does this dump have lamps but not one LED channel among them?  Godfather
# sets its lamps' channels a while after its tables are first readable, so the
# first good read has every lamp on channel 0 and the playfield page draws
# them all dark (PAD-1973).
lamps_unwired() {
    python3 - "$1" <<'PY'
import json, sys
try:
    lamps = json.load(open(sys.argv[1])).get('lamps') or []
except Exception:
    sys.exit(1)
sys.exit(0 if lamps and not any(l.get('channel') for l in lamps) else 1)
PY
}

# Read the tables again until the lamps have channels, then put that read in
# place of $DUMP; the page picks the new file up by itself.  Gives up after
# three minutes, or as soon as the game is gone.  Runs as its own session
# (--rewire-lamps), so it outlives the WSL call that booted the game.
rewire_lamps() {
    local tmp="$DUMP.rewire"
    for _ in $(seq 1 90); do
        sleep 2
        [ "$(jjp_game_count)" = "0" ] && break
        if python3 "$HERE/swdump.py" --out "$tmp" --quiet                 --devices-dir "$DEVICES_DIR"                 ${PF:+--pf "$PF"} 2>/dev/null                 && dump_ok "$tmp" && ! lamps_unwired "$tmp"; then
            # The game may have changed its switches since the first read too: keep
            # this map as the title's own, and clear what it changed (PAD-2518).
            cp -f "$DUMP" "$DUMP.was" 2>/dev/null
            mv -f "$tmp" "$DUMP"
            save_title_dump "$(jjp_title)"
            python3 "$HERE/seed_rest.py" "$DUMP" --settle --was "$DUMP.was"
            rm -f "$DUMP.was"
            echo "jjpsw_launch.sh: lamp channels read"
            break
        fi
    done
    rm -f "$tmp"
}
rewire_lamps_later() {
    setsid bash "$HERE/jjpsw_launch.sh" --rewire-lamps >>$JJP_LOG_DIR/jjp_ui.log 2>&1 </dev/null &
}

# Keep a copy of $DUMP under the title's own name, for every rig slot.  $DUMP is
# whichever title ran LAST, and the rest seed before a boot needs this title's
# (PAD-2518: seed_rest.py, jjpslot.saved_devices_json).
save_title_dump() {
    local to="${JJP_SAVED_DUMPS_DIR:-/var/tmp}/jjp_devices.$1.json"
    dump_is_this_title "$DUMP" "$1" || return 0
    cp -f "$DUMP" "$to.$$" 2>/dev/null && chmod 644 "$to.$$" && mv -f "$to.$$" "$to"
    rm -f "$to.$$"
}

# Read the RUNNING game's tables into $DUMP.  0 = they are there (full, or
# sparse but this title's); otherwise the reason is printed and returned.
read_tables() {
    # Each read goes to a SIDE file and replaces $DUMP only when it is good.
    # $DUMP is what the boot menu's matrix opens from before the next game
    # exists, so a read that never completed must not stand in for tables that
    # did: a Stop that landed mid-read left a 23-name, uncalibrated dump over
    # good saved ones (2026-09-13), and the next menu opened cabinet-only.
    local ok=0 title tmp="$DUMP.reading"
    rm -f "$tmp"
    for _ in $(seq 1 16); do
        # --pf is the PHOTO'S SIZE, not the photo: calibrate() needs it to tell
        # an impossible inches->pixels scale from a possible one (a scale whose
        # playfield would be taller than the picture of it is wrong).  Without
        # it the calibration still works, just without that check.
        if python3 "$HERE/swdump.py" --out "$tmp" --quiet \
                --devices-dir "$DEVICES_DIR" \
                ${PF:+--pf "$PF"} 2>/dev/null \
                && dump_ok "$tmp"; then
            ok=1; break
        fi
        sleep 2
    done
    title=$(jjp_title)
    if [ "$ok" = "1" ]; then
        mv -f "$tmp" "$DUMP"
        save_title_dump "$title"
        lamps_unwired "$DUMP" && rewire_lamps_later
        return 0
    fi
    if [ -s "$DUMP" ] && dump_is_this_title "$DUMP" "$title" && dump_ok "$DUMP"; then
        rm -f "$tmp"
        echo "jjpsw_launch.sh: the game's tables were not complete yet - keeping $title's saved ones" >&2
        return 0
    fi
    [ -s "$tmp" ] && mv -f "$tmp" "$DUMP"
    if [ ! -s "$DUMP" ]; then
        echo "jjpsw_launch.sh: could not read the device tables" >&2; return 4
    fi
    # A sparse dump OF THIS TITLE is worth opening - the names fill in as the
    # game finishes its constructors.  A dump of a DIFFERENT title is not: it
    # would draw another game's switches on this game's playfield, every one of
    # them wrong and none of them saying so.
    if ! dump_is_this_title "$DUMP" "$title"; then
        echo "jjpsw_launch.sh: the cached device tables are NOT $title's" >&2
        echo "  ($DUMP was left by a different title), and reading this" >&2
        echo "  game's tables failed.  Refusing to open the matrix onto" >&2
        echo "  another game's switches - start the game again, or wait for" >&2
        echo "  it to finish initialising and re-run this script." >&2
        return 5
    fi
    echo "jjpsw_launch.sh: device tables still sparse after retries -" >&2
    echo "  opening the matrix with what was read (some switches may" >&2
    echo "  show 'not used' until the game finishes initialising)." >&2
    return 0
}

# The Windows Python the web window is shown with (PAD's own: pywebview), or
# "" - Spike 2's finder, asked in a subshell so nothing it sets leaks here.
win_pf_python() {
    [ -n "${JJP_PF_WIN_PYTHON:-}" ] && { printf '%s\n' "$JJP_PF_WIN_PYTHON"; return; }
    bash -c '. "$1/../spike2_emu/padpath.sh" >/dev/null 2>&1 || exit 0
             p=$(pad_win_pf_python 2>/dev/null)
             [ -n "$p" ] || p=$(pad_win_pf_python_any 2>/dev/null)
             printf "%s\n" "$p"' _ "$HERE" 2>/dev/null
}

# open_matrix TABLES MODE [what the log line adds]
open_matrix() {
    chmod 666 "$1" 2>/dev/null
    chmod 666 /dev/shm${JJP_SHM_NAME:-/jjp_switches} 2>/dev/null
    # PAD-1956: the virtual playfield is the Spike 2 page (jjppf.py), served
    # here next to the switch block and shown by PAD's Windows Python, so it
    # is the same window Spike 2 has.  The Tk window (jjpsw.py) is kept for a
    # PC with no Windows Python to show it, and for JJP_PF_WINDOW=tk.
    local winpy=""
    [ "${JJP_PF_WINDOW:-}" = tk ] || winpy=$(win_pf_python)
    if [ -n "$winpy" ]; then
        # As root, not the desktop user: Pause freezes the game, which runs
        # as root.  The game window's key helper still runs as the user.
        setsid python3 "$HERE/jjppf.py" --devices "$1" ${PF:+--pf "$PF"} \
            --game-display "${JJP_NESTED:-:1}" --keys-user "$USER_NAME" \
            --win-python "$winpy" \
            >>$JJP_LOG_DIR/jjp_ui.log 2>&1 </dev/null &
    else
        # Backgrounded, not exec'd: this is one of watch.sh's steps and must
        # RETURN.  setsid so the window outlives the WSL session that started
        # it.  --game-display: the game's own window takes the matrix keys
        # too (jjpkeys.py grabs them on the nested display).
        setsid sudo -u "$USER_NAME" env DISPLAY="${JJP_UI_DISPLAY:-:0}" \
            python3 "$HERE/jjpsw.py" --devices "$1" ${PF:+--pf "$PF"} \
            --game-display "${JJP_NESTED:-:1}" \
            >>$JJP_LOG_DIR/jjp_ui.log 2>&1 </dev/null &
    fi
    sleep 2
    local ui
    ui=$(matrix_count)
    if [ "$ui" = "0" ]; then
        echo "jjpsw_launch.sh: the matrix exited immediately; see $JJP_LOG_DIR/jjp_ui.log" >&2
        tail -3 "$JJP_LOG_DIR/jjp_ui.log" >&2 2>/dev/null
        return 5
    fi
    echo "$2" > "$MODE_FILE"
    # Put it back on the monitor it was closed on.  Tk cannot do this itself:
    # under WSLg it reads its own position as -32768, so jjpsw.py keeps the SIZE
    # and the position is settled here, the same way the game window's is.
    # (The web window is a Windows one and keeps its own place.)
    if [ -n "$winpy" ]; then
        echo "switch matrix: the playfield window, shown with $winpy${3:+ - $3}"
        return 0
    fi
    bash "$HERE/winpos.sh" restore matrix || true
    echo "switch matrix: ${ui} process(es) on ${JJP_UI_DISPLAY:-:0}${3:+ - $3}"
    return 0
}

# Close the matrix the way stop.sh does - asked, so WSLg releases its surface
# instead of leaving a ghost - after saving where it is.
close_matrix() {
    bash "$HERE/winpos.sh" save matrix || true
    jjp_slot_pkill -TERM 'jjpsw\.py|jjppf\.py'
    for _ in 1 2 3 4 5 6; do
        [ "$(matrix_count)" = "0" ] && break
        sleep 0.5
    done
    jjp_slot_pkill -KILL 'jjpsw\.py|jjppf\.py'
    rm -f "$MODE_FILE"
}

# The five switches a boot menu reads, at the JJP I/O board's addresses - the
# same bytes jjpselect's input_jjpio.c reads: LEFT flipper byte 1 bit 0, RIGHT
# flipper byte 1 bit 2, START byte 3 bit 0 (jjpcrt's, platform-wide), and the
# front Volume+ / Volume- buttons byte 1 bits 5 and 6 (GNR's device table;
# item 120) - the direct region, active LOW; frame_bit is a MASK, as swdump
# writes it.  The symbols are the ones the matrix's keymap resolves, so Left /
# Right / 1 / Up / Down work as in a game.
write_cabinet_dump() {
    python3 - "$CAB" "$(jjp_title)" <<'PY'
import json, sys
sw = [('dswitch_l_flipper_lo', 'Left Flipper', 1, 0x01),
      ('dswitch_r_flipper_lo', 'Right Flipper', 1, 0x04),
      ('dswitch_start', 'Start Button', 3, 0x01),
      ('dswitch_plus', 'Up / Volume+ Button', 1, 0x20),
      ('dswitch_minus', 'Down / Volume- Button', 1, 0x40)]
json.dump({'cabinet_only': True, 'elf': '', 'title': sys.argv[2],
           'calibration': {'ok': False}, 'lamps': [], 'coils': [],
           'switches': [{'index': i, 'symbol': s, 'name': n, 'addr': 0,
                         'kind': 'switch', 'frame_byte': fb, 'frame_bit': m,
                         'group': 0, 'inverted': False, 'live_closed': False,
                         'x': None, 'y': None}
                        for i, (s, n, fb, m) in enumerate(sw)]},
          open(sys.argv[1], 'w'))
PY
}

# The matrix for a boot menu: this title's saved tables when there are some,
# the three cabinet switches when there are none.
open_for_menu() {
    # a menu comes before its game: a matrix onto a game's tables is a last run's
    if [ "$(cat "$MODE_FILE" 2>/dev/null)" = "full" ] && [ "$(matrix_count)" != "0" ]; then
        echo "switch matrix: the open one is a last game's - closing it for this run's"
        close_matrix
    fi
    if [ "$(matrix_count)" != "0" ]; then
        echo "switch matrix: already open"
        return 0
    fi
    if [ -s "$DUMP" ] && dump_is_this_title "$DUMP" "$(jjp_title)" && dump_ok "$DUMP"; then
        open_matrix "$DUMP" cached \
            "the flippers and Start work now (Left / Right / 1, in it or in the game window)"
    else
        write_cabinet_dump || { echo "jjpsw_launch.sh: could not write $CAB" >&2; return 4; }
        open_matrix "$CAB" cabinet \
            "the flippers and Start only (Left / Right / 1, in it or in the game window) - the playfield opens once the game is up"
    fi
}

# Once the game is up: its tables into $DUMP, and a cabinet-only matrix
# reopened onto them (a matrix opened from saved tables already has them).
after_game() {
    read_tables || return $?
    if [ "$(cat "$MODE_FILE" 2>/dev/null)" = "cabinet" ] && [ "$(matrix_count)" != "0" ]; then
        close_matrix
        open_matrix "$DUMP" full "reopened onto the game's own tables"
        return $?
    fi
    echo "switch matrix: open; this title's tables refreshed"
    return 0
}

# PAD-1956: a matrix opened onto a game's own tables ("full") belongs to that
# game.  One still open when a later game starts - a run that ended without
# Stop, or a stop by an older copy of the rig - was kept as "already open",
# and if its window had gone there was no playfield at all.  It is closed so
# the new game gets its own.
close_stale_matrix() {
    [ "$(matrix_count)" != "0" ] || return 0
    [ "$(cat "$MODE_FILE" 2>/dev/null)" = "full" ] || return 0
    [ -f "$JJP_PID_FILE" ] && [ "$JJP_PID_FILE" -nt "$MODE_FILE" ] || return 0
    echo "switch matrix: the open one is a last game's - closing it for this game's"
    close_matrix
}

spawn_waiter() {
    jjp_slot_pkill 'jjpsw_launch\.sh --await-game'
    setsid bash "$HERE/jjpsw_launch.sh" --await-game >>$JJP_LOG_DIR/jjp_ui.log 2>&1 </dev/null &
}

if [ "$(id -u)" = "0" ]; then
    case "$MODE" in
    --menu)
        open_for_menu
        exit $?
        ;;
    --rewire-lamps)
        rewire_lamps
        exit 0
        ;;
    --dump-only)
        # A HIDDEN run (PAD_HIDDEN=1) opens no matrix, but the next boot's rest
        # seed (seed_rest.py) and jjppoke.py read this title's tables from
        # $DUMP - left stale, a GnR run seeded an EMPTY trough off an older
        # build's table and Start only asked for money (PAD-1335).
        read_tables
        exit $?
        ;;
    --await-game)
        # Up to ten minutes in the menu, and gone as soon as the run is: a menu
        # that closed with no game after it (a Stop) has nothing to read.
        quiet=0
        for _ in $(seq 1 300); do
            [ "$(jjp_game_count)" != "0" ] && break
            if [ "$(jjp_select_count)" = "0" ]; then
                quiet=$((quiet + 1))
                [ "$quiet" -ge 6 ] && exit 0
            else
                quiet=0
            fi
            sleep 2
        done
        [ "$(jjp_game_count)" = "0" ] && exit 0
        echo "$(date +%H:%M:%S) jjpsw_launch.sh: the game is up after the boot menu - reading its tables"
        after_game
        exit $?
        ;;
    "")
        close_stale_matrix
        if [ "$(matrix_count)" != "0" ]; then
            if [ "$(jjp_game_count)" = "0" ]; then
                spawn_waiter
                echo "switch matrix: open for the boot menu; the game's own tables are read once it is up"
                exit 0
            fi
            after_game
            exit $?
        fi
        if [ "$(jjp_game_count)" = "0" ]; then
            if [ "$(jjp_select_count)" != "0" ]; then
                open_for_menu || exit $?
                spawn_waiter
                exit 0
            fi
            echo "jjpsw_launch.sh: no game running - start one first" >&2
            exit 3
        fi
        read_tables || exit $?
        open_matrix "$DUMP" full
        exit $?
        ;;
    *)
        echo "usage: jjpsw_launch.sh [--menu | --await-game | --dump-only | --rewire-lamps]" >&2
        exit 64
        ;;
    esac
fi

# Already the desktop user (a Linux desktop, or someone ran it by hand).
# NOTE reading the game's memory needs root, so this branch only works when the
# game is running as this same user - which is why the GUI calls the script as
# root and lets the root branch above drop privileges for the UI alone.
python3 "$HERE/swdump.py" --out "$DUMP" --quiet || {
    echo "jjpsw_launch.sh: cannot read the game's tables as $(id -un);" >&2
    echo "  run this as root - it drops to the desktop user for the UI." >&2
    exit 4; }
exec python3 "$HERE/jjpsw.py" --devices "$DUMP" ${PF:+--pf "$PF"} --game-display "${JJP_NESTED:-:1}"
