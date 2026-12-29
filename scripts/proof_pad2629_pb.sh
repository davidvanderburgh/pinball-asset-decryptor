#!/bin/bash
# proof_pad2629_pb.sh <stage dir> <out dir> <port> <switch 1> <switch 2> - a challenge of the week on Queen 2.1G, hidden and
# muted, over three boots (proof_pad2629_makers.sh says which).  As root in PAD-Runtime.  <stage dir>: proof_pad2629_stage.py
# pb's; the switches are names of tools/pb_modes/ports/queen-2.1G.json.
set -u
ST=$1; O=$2; PORT=$3; WHO=PAD-2629
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pbio_emu; L=$W/tools/spike2_emu/riglock.sh
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Pinball Brothers/pbq0210G.upd"
mkdir -p "$O"; exec > >(tee "$O/run.txt") 2>&1
swn() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); i=d.get("switch_ids"); n=sys.argv[2]
print(i[n] if isinstance(i, dict) else i[d["switches"].index(n)] if i else d["switches"].index(n))' "$W/tools/pb_modes/ports/queen-2.1G.json" "$1"; }
ONE=$(swn "$4"); TWO=$(swn "$5"); K="KAIJU RUSH"; R="KING'S LAST RANSOM"
S=; for _ in $(seq 240); do S=$(bash "$L" take --any "$WHO" "weekly boards on Queen" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 15; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
. "$T/pbiopath.sh"; RIGD=$PBIO_RIG; LOG=$RIGD/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "weekly boards on Queen" > /dev/null 2>&1; done ) & KEEP=$!
SRV=
trap 'cp "$LOG" "$O/last.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP $SRV; bash "$L" release "$S" "$WHO"; echo RUN-DONE' EXIT
say() { echo "[$(date +%T)] $*"; }
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
count() { local c; c=$(grep -acE "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
wl() { local i; for i in $(seq $(($2 * 4))); do [ "$(count "$1")" -gt "${3:-0}" ] && return 0; sleep 0.25; done; return 1; }
shot() { bash "$T/shot.sh" "$O/$1.png" main > /dev/null 2>&1; }
no() { shot fail; say "FAIL $*"; grep -a "weekly challenge\|mode boards\|KAIJU\|KING" "$LOG" | tail -12 | cut -c1-200; exit 3; }
boot() {         # boot <n>: the server comes up in the game's own network once there is one
    say "rig $S, boot $1"; bash "$T/stop.sh" > /dev/null 2>&1; rm -f "$LOG"
    PADVM_DIR=$ST/vm bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
    grep -q "running=1\|attract" "$O/watch.log" || no "boot: $(tail -n 3 "$O/watch.log")"
    [ "$1" = 3 ] && return
    nsenter -t "$(cat "$RIGD/ns.pid")" -n python3 "$W/scripts/proof_pad2604_server.py" "$ST" "$PORT" "$O/offset" "$O/state.json" >> "$O/server.out" 2>&1 < /dev/null & SRV=$!
}
week() { wl "weekly challenge: week [0-9]+ has $1" "${2:-90}" || no "the week's mode is not $1"; say "$(grep -aE "weekly challenge: week [0-9]+ has" "$LOG" | tail -1 | sed 's/.*weekly/weekly/')"; }
card() {
    local n; n=$(count 'attract item 1 up'); wl 'attract item 1 up' 260 "$n" || no "no attract card"
    sleep 2; shot "$1"; say "card: $(grep -a 'attract item 1 up' "$LOG" | tail -1 | sed 's/.*up//')"
}
play() {         # play <the week's switch> <the waiting one> <the week's mode> <the waiting mode> <name>
    local k b
    for k in $(seq 5); do tap 82 1.3; done; tap 75 4
    ctl plunge; sleep 4
    for k in 1 2 3 4; do tap "$2" 2; [ "$(count "$4.*waits for its week")" -gt 0 ] && break; done
    [ "$(count "$4.*waits for its week")" -gt 0 ] || no "$4 was not refused"
    say "refused: $(grep -a "$4.*waits for its week" "$LOG" | tail -1 | cut -c1-160)"; shot "$5_refused"
    for k in 1 2 3 4; do tap "$1" 2; [ "$(count "$3.*(start|begin)")" -gt 0 ] && break; done
    [ "$(count "$3.*(start|begin)")" -gt 0 ] || no "$3 did not start"
    shot "$5_playing"; for k in 1 2 3; do tap "$1" 1; done; sleep 14
    for b in 1 2 3 4 5 6 7 8; do
        [ "$(count 'posted to the board')" -gt 0 ] && break
        ctl plunge; sleep 3; for k in 46 5 14 15 25 49; do tap $k 1; done; sleep 16; ctl drain; sleep 9
    done
    wl 'posted to the board' 40 || no "the run was not posted"
    say "$(grep -a 'posted to the board' "$LOG" | tail -1 | cut -c1-200)"
}
echo 0 > "$O/offset"; rm -f "${O:?}/state.json" "${O:?}/server.out"
boot 1; week "$K"; card week1_before; play "$ONE" "$TWO" "$K" "$R" week1; card week1_after; cp "$LOG" "$O/week1.log"
kill $SRV; echo 604800 > "$O/offset"
boot 2; week "$R" 150; wl "last week's winner is" 60 || no "no winner"; say "$(grep -a "last week's winner is" "$LOG" | tail -1 | sed 's/.*weekly/weekly/')"
card week2_before; play "$TWO" "$ONE" "$R" "$K" week2; cp "$LOG" "$O/week2.log"
kill $SRV; SRV=
boot 3; week "$K"; card server_off; cp "$LOG" "$O/week3.log"
say "PASS Queen"
