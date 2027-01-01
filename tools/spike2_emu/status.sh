#!/bin/bash
# status.sh - ONE machine-readable snapshot of the rig, for the PAD Emulate tab.
#
# Emits key=value lines and nothing else, so the GUI never has to parse prose:
#
#   running=0|1        the guest is up
#   procs=<n>          all five rig processes (see alive.sh)
#   cpu=<pct>          guest CPU, percent of one core
#   rss=<mb>           guest resident memory
#   host_cpu=<pct>     renderer CPU
#   state=<word>       off | booting | techalerts | running
#   boot_pct=<n>       0-100 through the boot, while booting (bootprog.py)
#   boot_words=<text>  what that step is, in words
#   fps=<n>            renderer frames per second, blank if not reported yet
#   gl_fallback=<why>  the renderer lost the GPU and draws in SOFTWARE; why is
#                      watch.sh's verdict (gpulost, loader, surface, unknown...)
#                      - absent on a GPU run and on software by request
#   pcm=<frames>       PCM frames actually played out to the speakers
#   drop=<frames>      PCM frames dropped (should stay 0)
#   log=<path>
#
# state=techalerts vs running is the `[gst] factory_make` count: the game sits on
# Tech Alerts waiting for an operator to press something, and 3 means it is still
# waiting rather than stuck. That distinction cost this project a whole pass, so
# it is computed here once rather than re-derived by every caller.
. "$(dirname "$0")/padpath.sh"
set -u
LOG=${1:-$PAD_LOGDIR/gzwatch.log}
S=$RIG
# shellcheck source=gamestate.sh
. "$S/gamestate.sh"

pid=$(pad_pids -x game | head -1)
hpid=$(pad_pids -x padglhost | head -1)

# ASK alive.sh, do not keep a second list here. This used to count four things
# plus a pattern ('Godzilla Pro emulator') that had not matched anything for
# months, so the app's idea of "a run is up" was built on a list that had
# already drifted - the same drift that let seven leaked processes hide behind
# "TOTAL STILL RUNNING : 0". --procs is deliberately the count WITHOUT card
# mounts: an idle mount is worth reporting as unclean, but it must not make the
# app's button say "Stop emulator".
procs=$(bash "$S/alive.sh" --procs)
# `pgrep -c` PRINTS 0 and ALSO exits non-zero on no match, so `|| echo 0` emits
# "0\n0" and breaks every arithmetic use downstream. Take the value, default it.
n() { pad_count "$@"; }

echo "procs=$procs"
echo "log=$LOG"
echo "rig_slot=$PAD_SLOT"

# When the saves last changed. The app's slot list refreshes itself the
# moment this token moves - a playfield save, a CLI pack or delete - instead
# of a human pressing Refresh (tester, 2026-08-10: "it should be event
# based"). Max over the saves DIR mtime, every per-game DIR (item 39: slots
# live at saves/<game>/<slot> now, and a save or delete inside a game's
# directory moves that directory, not saves/ itself) and every slot.meta at
# either depth (a label rename touches only that file). Absent when nothing
# is saved yet.
# The Spike 3 rig's saves count too (PAD-2723): the tab shows them in the same
# place. Nothing is said while a save is being made: its slot is not whole yet.
S3SAVES=${PAD_S3_SAVES:-${PAD_S3_HOME:-/var/lib/pad-s3}/saves}
sm=$(stat -c %.Y "$PAD_ROOT/saves" "$PAD_ROOT"/saves/*/ \
     "$PAD_ROOT"/saves/*/slot.meta "$PAD_ROOT"/saves/*/*/slot.meta \
     "$S3SAVES"/*/ "$S3SAVES"/*/*/slot.meta \
     2>/dev/null | sort -n | tail -1)
[ -z "$sm" ] || [ -n "$(find "$PAD_ROOT"/saves/*/.*.saving -mmin -5 2>/dev/null)" ] ||
    echo "saves_mtime=$sm"

if [ -z "$pid" ]; then
    echo "running=0"
    echo "state=off"
    exit 0
fi
echo "running=1"
# how long ago this game started, in seconds: after a Restart game the old one still answers for a while, and it is
# older than the restart (PAD-2348). No line at all when it is gone by now: it was on its way out.
awk 'NR == FNR { up = $1; next } { sub(/.*\) /, ""); printf "game_age=%.1f\n", up - $20 / 100 }' \
    /proc/uptime "/proc/$pid/stat" 2>/dev/null

read -r cpu rss <<<"$(ps -o pcpu=,rss= -p "$pid" 2>/dev/null)"
echo "cpu=${cpu:-0}"
echo "rss=$(( ${rss:-0} / 1024 ))"
if [ -n "$hpid" ]; then
    echo "host_cpu=$(ps -o pcpu= -p "$hpid" 2>/dev/null | tr -d ' ')"
fi

# WHERE THE GAME IS. Asked of gamestate.sh, which is also what autoattract.sh
# asks, because these two used to disagree: with the game sitting in attract
# mode on its high-score screen, autoattract.sh said "past Tech Alerts after 3
# presses" while this script reported state=techalerts to the app, and the app
# is the one David reads. The rule that did it counted `gst] factory_make` and
# wanted more than ten; that count only ever exceeded ten because the video bug
# was rebuilding the pipeline 25 times a second, and a whole run now makes
# eight. See gamestate.sh for the full story - do not reinvent the count here.
ST=$(gs_state "$LOG")
echo "state=$ST"
# HOW FAR THROUGH THE BOOT (PAD-744): the steps inside Boot and Node boards,
# from bootprog.py - the playfield window reads the same module, so the two
# say the same thing. Only while booting: it reads the whole log.
if [ "$ST" != attract ]; then
    python3 "$S/bootprog.py" "$(dirname "$LOG")" 2>/dev/null
fi

# Whether the auto-advance helper is still working on it. The tab uses this to
# say "advancing on its own" rather than "press a switch yourself", which is
# the difference between a wait and a job for the human.
echo "auto=$(n -f autoattract.sh)"

# ...AND HOW IT ENDED, which nothing reported until now. autoattract.sh exits
# after a fixed number of presses whether or not they worked, and it says so
# clearly in its own log - a log nobody reads while the app quietly shows the
# same state word forever. `auto=0` alone cannot tell "finished the job" from
# "gave up", and those need opposite things from the human. The last line of
# its log is the answer, so publish it.
#   ok      - it reached attract, or found the game already past
#   gaveup  - the presses did not clear it (the game may be on the service menu)
#   working - still going
#   none    - it was never started (Skip to attract mode unticked)
#   mainslock - it stood down on purpose: a US machine on 50 Hz mains, whose
#             refusal screen the run was set to show (PAD-173)
AUTOLOG=$PAD_LOGDIR/padauto.log
if [ "$(n -f autoattract.sh)" != 0 ]; then
    echo "auto_result=working"
elif [ ! -r "$AUTOLOG" ]; then
    echo "auto_result=none"
elif grep -aq '\[auto\] mains lock' "$AUTOLOG"; then
    echo "auto_result=mainslock"
elif grep -aq 'past Tech Alerts\|already past\|nothing to do' "$AUTOLOG"; then
    echo "auto_result=ok"
elif grep -aq 'presses did not clear it\|gave up' "$AUTOLOG"; then
    echo "auto_result=gaveup"
else
    echo "auto_result=none"
fi

# The renderer prints its rate every 2 s; take the most recent.
f=$(grep -ao '[0-9.]* fps' "$PAD_LOGDIR/padglhost.log" 2>/dev/null | tail -1)
[ -n "$f" ] && echo "fps=${f% fps}"

# WHY THE RENDERER IS IN SOFTWARE, when it fell there (PAD-497). David saw the
# stutter; the run log said only "eglInitialize failed" and "TRYING THE
# RENDERER AGAIN IN SOFTWARE", and this row of the tab said "200% CPU, 30 fps"
# with no word that it used to draw on the GPU at 7.5%. watch.sh writes the
# file only after a GPU attempt failed.
g=$(head -1 "$PAD_LOGDIR/padglhost.log.fallback" 2>/dev/null | tr -cd 'a-z')
[ -n "$g" ] && echo "gl_fallback=$g"

# Audio comes from the PAD_AUDIO_DUMP line, which watch.sh only emits when
# PAD_AUDIO_DUMP is set; blank is "not being sampled", not "no audio".
a=$(grep -a '\[aud\] ---' "$LOG" 2>/dev/null | tail -1)
if [ -n "$a" ]; then
    echo "pcm=$(sed -n 's/.*played=\([0-9]*\).*/\1/p' <<<"$a")"
    echo "drop=$(sed -n 's/.*dropped=\([0-9]*\).*/\1/p' <<<"$a")"
fi
exit 0
