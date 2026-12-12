#!/bin/bash
bash "$(cd "$(dirname "$0")/../.." && pwd)/jjplock.sh" take PAD-2071 "holding rig 0 for the slot proof" || exit 75
# PAD-2071 proof: two JJP titles on two rig slots at once, hidden and muted.
#   sudo bash two_titles.sh            (in the WSL distro the rig runs in)
# T1 / T2 name the ISOs in /mnt/d/Pinball/images/JJP (default Guns N' Roses on
# rig 1, Wonka on rig 2). Each title needs its own key attached: a Sentinel key
# opens one title. Rig 0 is held for the run so no other ticket starts on it.
# Output (screenshots, logs) goes to $OUT (default /mnt/c/tmp/PAD-2071/proof).
# RBUS=<busid> borrows the other PC's key over USB/IP for the run and gives it
# back after; only when David says that key is free.
set -u
EMU=$(cd "$(dirname "$0")/../.." && pwd); D=${OUT:-/mnt/c/tmp/PAD-2071/proof}; mkdir -p "$D"
export HOME=/home/david PAD_LABEL=PAD-2071 PAD_HIDDEN=1 PAD_AUDIO=0
L() { bash "$EMU/jjplock.sh" "$@"; }
L take --slot 1 PAD-2071 "slot proof: title 1" || exit 75
L take --slot 2 PAD-2071 "slot proof: title 2" || exit 75
T1=${T1:-GunsNRoses-v03.03}; T2=${T2:-Wonka-v03.03}
USBIP="/mnt/c/Program Files/usbipd-win/WSL/usbip"
log() { echo "[$(date +%T)] $*" | tee -a "$D/proof.log"; }
keys() { grep -l '^0529$' /sys/bus/usb/devices/*/idVendor 2>/dev/null | wc -l; }
boot() {   # <slot> <iso name>
    ( export PAD_SLOT=$1 JJP_ISO=/mnt/d/Pinball/images/JJP/$2.iso
      bash "$EMU/killgame.sh" >/dev/null 2>&1
      bash "$EMU/watch.sh" > "$D/watch$1.log" 2>&1 ); echo "$?"
}
drive() {  # <slot> <step>...
    ( export PAD_SLOT=$1; . "$EMU/padpath.sh"; shift
      printf '%s\n' "$@" > "$JJP_SLOT_DIR/steps.txt"
      python3 "$EMU/jjpdrive.py" "$JJP_SLOT_DIR/steps.txt" >> "$D/drive$PAD_SLOT.log" 2>&1 )
}
games() {  # <slot>: live game pids in that slot's jail
    ( export PAD_SLOT=$1; . "$EMU/padpath.sh"; jjp_rig_pids game | tr '\n' ' ' )
}
start_game() { drive "$1" "press dswitch_coin_1" "press dswitch_coin_1" "sleep 1" "press dswitch_start"; }

: > "$D/proof.log"
log "sync: $(timeout 8 sync && echo ok || echo WEDGED)"
log "keys attached before: $(keys)"
REMOTE=0
if [ -n "${RBUS:-}" ] && [ "$(keys)" -lt 2 ]; then
    "$USBIP" --tcp-port 3240 attach -r 100.72.6.77 -b "$RBUS" >> "$D/proof.log" 2>&1 && REMOTE=1
    sleep 3; log "keys attached after borrowing the other PC's: $(keys)"
fi

log "boot slot 1: $T1"; log "slot 1 watch rc=$(boot 1 "$T1") games: $(games 1)"
log "boot slot 2: $T2"; log "slot 2 watch rc=$(boot 2 "$T2") games: $(games 2)"
grep -hE 'H00[0-9]+|KEY NOT|licen' "$D/watch1.log" "$D/watch2.log" | head -5 | tee -a "$D/proof.log"
L list | tee -a "$D/proof.log"

log "attract: waiting 120 s"; sleep 120
drive 1 "shot $D/s1_attract.png"; drive 2 "shot $D/s2_attract.png"
log "games: slot1=[$(games 1)] slot2=[$(games 2)]"

log "start a game on slot 1 only"; start_game 1; sleep 20
drive 1 "shot $D/s1_game.png"; drive 2 "shot $D/s2_still_attract.png"
log "start a game on slot 2"; start_game 2; sleep 20
drive 2 "shot $D/s2_game.png"; drive 1 "shot $D/s1_game_both.png"
for s in 1 2; do for p in $(games $s); do
    log "slot $s pid $p root=$(readlink /proc/$p/root) DISPLAY=$(tr '\0' '\n' </proc/$p/environ | sed -n 's/^DISPLAY=//p') shm=$(tr '\0' '\n' </proc/$p/environ | sed -n 's/^JJP_SHM_NAME=//p')"
    break; done; done
ls -l /dev/shm | grep jjp_switches | tee -a "$D/proof.log"
L list | tee -a "$D/proof.log"
B=$(L list --json | sed -n 's/.*"board":"\([^"]*\)".*/\1/p'); log "board: $(cd "$B" && ls jjp-* | tr '\n' ' ')"
G2=$(games 2)

log "stop slot 1"; ( export PAD_SLOT=1; bash "$EMU/killgame.sh" >> "$D/proof.log" 2>&1 )
sleep 20
log "after: slot1=[$(games 1)] slot2=[$(games 2)] (slot 2 before: [$G2])"
drive 2 "press dswitch_l_flipper_lo" "sleep 2" "shot $D/s2_after_slot1_stopped.png"
L list | tee -a "$D/proof.log"

log "stop slot 2"; ( export PAD_SLOT=2; bash "$EMU/killgame.sh" >> "$D/proof.log" 2>&1 )
grep -hE 'H00[0-9]+|KEY NOT' "$D"/watch*.log /var/tmp/jjp_slot1/jjp_game.log /var/tmp/jjp_slot2/jjp_game.log 2>/dev/null | sort | uniq -c | head | tee -a "$D/proof.log"
cp -f /var/tmp/jjp_slot1/jjp_game.log "$D/game1.log" 2>/dev/null; cp -f /var/tmp/jjp_slot2/jjp_game.log "$D/game2.log" 2>/dev/null
if [ "$REMOTE" = 1 ]; then
    port=$("$USBIP" port 2>/dev/null | awk '/^Port/{p=$2} /100\.72\.6\.77/{sub(":","",p); print p+0; exit}')
    [ -n "$port" ] && "$USBIP" detach -p "$port" >> "$D/proof.log" 2>&1 && log "gave the other PC's key back (port $port)"
fi
PAD_SLOT=1 L release PAD-2071; PAD_SLOT=2 L release PAD-2071; L release PAD-2071
L list | tee -a "$D/proof.log"
log "done"
