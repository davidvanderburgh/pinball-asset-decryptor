#!/bin/bash
# proof_pad2691.sh predator|ed|tcm|bj|rm|ac|okt|dune|looney <out dir> [<group to stand up> [<group to knock down>]] - the drop target
# block in a real game on its rig: one slot, hidden and muted, as root in PAD-Runtime (python3 with the repo's needs). The mode DROP
# (tools/spooky_emu/modes/proc/proof_pad2691.py) is staged; a game is started; one target of each group is put down, as a ball does;
# the mode's start switch is hit. The rig's targets follow the coils: when the log says a coil pulled, its switches read as they do then.
# PAD-2789: HITS=1 plays When a drop target is hit instead (proof_pad2789.py): the two groups are the one it listens to and the
# (dune needs BOF_KEYS, the app's title_keys(), in the environment.)
# one it knocks down itself; what it says has to be one line for each target put down, and none for its own.
# PAD-2748: STATES=1 plays the "is it up or down" conditions (proof_pad2748.py) on the one group: its targets are put down one by
# one, then the mode stands them up; each time the mode has to say what every target, the group and all the banks are.
# Leaves run.txt (the block's own lines) and pad.log. rc 0: every coil was answered for and the knock-down round trip was seen.
set -u
TITLE=$1; O=$2; UP=${3:-*}; DOWN=${4:-}; WHO=${WHO:-PAD-2691}; HITS=${HITS:-}; STATES=${STATES:-}; STAGE=proof_pad2691.py
[ -n "$HITS" ] && STAGE=proof_pad2789.py; [ -n "$STATES" ] && STAGE=proof_pad2748.py
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
say() { echo "$(date +%H:%M:%S) $*"; }
case $TITLE in
    predator) K=pb; LABEL=predator-1.0.1; UPD="$IM/Pinball Brothers/pbpp_predator_game_1_0_1.upd" ;;
    ed) K=unity; LABEL=evil_dead-2026.07.15; UPD=$IM/Spooky/2026.07.15.ed ;;
    tcm) K=unity; LABEL=texas_chainsaw-1.00; UPD=$IM/Spooky/tcm-1_00.pkg ;;
    bj) K=unity; LABEL=beetlejuice-2026.09.15.11; UPD=$IM/Spooky/v2026.09.15.11.beetlejuice ;;
    looney) K=looney; LABEL=legends_of_tera-2025.10.08; UPD=$IM/Spooky/2025.10.08.looney ;;
    rm) K=rm; LABEL=rick_and_morty-2022.09.02; UPD=$IM/Spooky/rm-gamecode-20220902.pkg; D=RickAndMorty ;;
    ac) K=rm; LABEL=alice_cooper-1.1.0.5; UPD=$IM/Spooky/ac-gamecode.pkg; D=code ;;
    okt) K=ap; LABEL=oktoberfest-22.09.19; UPD=$(ls "$IM"/AP/okto-gamecode_22.09.19.pkg | head -1) ;;
    dune) K=bof; LABEL=dune-2026.11.10; UPD=$IM/BoF/dune.fun ;;
    *) echo "no such title"; exit 2 ;;
esac
case $K in pb) M=pb ;; bof) M=bof ;; ap) M=ap ;; *) M=spooky ;; esac
rm -rf "$O"; mkdir -p "$O"
python3 "$W/tools/spooky_emu/modes/proc/$STAGE" $M $LABEL "$O" "$UP" "$DOWN" > "$O/stage.txt" 2>&1 || { cat "$O/stage.txt"; exit 1; }
PAD=$(sed -n 's/^PAD=//p' "$O/stage.txt"); HIT=$(sed -n 's/^STARTSW=//p' "$O/stage.txt")
S=
for _ in $(seq 360); do S=$(bash "$L" take --any $WHO "drop targets $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { say "no free rig"; exit 75; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
JOINED='PadModes joined'; BALL='ball[_ ]start'
case $K in
    pb) export PADVM_DIR=$PAD; T=$W/tools/pb_emu; . "$T/pbpath.sh"; LOG=$PB_RIG/vm/padvm.log; JOINED='modes:'
        set_() { bash "$T/ctl.sh" sw "$1" "$2"; }; tap() { bash "$T/ctl.sh" tap "$1"; }; act() { bash "$T/ctl.sh" "$1"; }
        eval "$(cd "$T" && python3 -c "import pbtitles as t; b = t.TITLES['predator']['cabinet']; print('COIN=%d START=%d' % (b['coin'], b['start']))")" ;;
    unity|looney) export SPK_PAD_OVERLAY=$PAD; T=$W/tools/spooky_emu; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log
        [ $K = looney ] && LOG=$SPK_RIG/tmp/pad_modes.log || JOINED='PadRuntime added'
        set_() { python3 "$T/sw.py" "$1" "$([ "$2" = 1 ] && echo on || echo off)"; }; tap() { python3 "$T/sw.py" "$1" pulse 200; }
        act() { python3 "$T/sw.py" "$1"; }; COIN=coin START=start ;;
    rm) export SPK_PAD_OVERLAY=$PAD; T=$W/tools/spooky_emu; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; LOG=$SPP_RIG/game/$D/pad/padmodes.log
        HIT=$(sed -n 's/^START=//p' "$O/stage.txt")
        set_() { bash "$T/proc/sw.sh" sw "$1" "$2"; }; tap() { bash "$T/proc/sw.sh" tap "$1" 150; }; COIN=coin1 START=startButton
        act() { if [ "$1" = plunge ]; then [ $TITLE = rm ] && tap launchBall || tap launchBallButton; else bash "$T/proc/sw.sh" "$1"; fi; } ;;
    ap) export PADMODES_DIR=$PAD; T=$W/tools/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log; HIT=$(sed -n 's/^START=//p' "$O/stage.txt")
        set_() { bash "$T/ctl.sh" sw "$1" "$2"; }; tap() { (cd "$T" && python3 sw.py "$1" tap 150); }; act() { bash "$T/ctl.sh" "$1"; }
        COIN=coin1 START=startButton ;;
    bof) export BOF_TITLE=dune BOF_PAD_OVERLAY=$PAD; T=$W/tools/bof_emu; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
        set_() { bash "$T/ctl.sh" sw "$1" "$2"; }; tap() { bash "$T/ctl.sh" tap "$1" 200; }; act() { bash "$T/ctl.sh" "$1"; }; COIN=0
        START=$(python3 -c "import json; print(json.load(open('$W/tools/bof_emu/modes/ports/$LABEL.json'))['switch_ids']['start'])") ;;
esac
( while sleep 60; do bash "$L" use "$S" $WHO "drop targets $TITLE"; done ) > /dev/null 2>&1 & KEEP=$!
FP=; WP=
off() {
    cp "$LOG" "$O/pad.log"; bash "$T/killgame.sh"; [ $K = rm ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"
    [ -n "$FP" ] && pkill -P $FP; kill $KEEP $FP $WP; bash "$L" release "$S" $WHO
}
trap 'off > /dev/null 2>&1' EXIT
wl() { local i; for i in $(seq $(($2 * 4))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.25; done; return 1; }
# the targets: "wire" is a coil's direction, name in the log, what its switches then read, its switches
sed -n 's/^UNIT=//p' "$O/stage.txt" | tr -d '\r' > "$O/units.txt"
follow() {
    tail -n +1 -F "$LOG" 2>/dev/null | while read -r ln; do
        case $ln in *"coil "*" pulsed"*|*"coil "*" fires"*) c=${ln#*coil }; c=${c%% pulsed*}; c=${c%% fires*} ;; *) continue ;; esac
        while IFS='|' read -r way coil val sws; do
            [ "$coil" = "$c" ] && for s in $sws; do sleep 0.1; set_ "$s" "$val" < /dev/null > /dev/null 2>&1; done
        done < "$O/units.txt"
    done
}
exec > >(tee "$O/run.txt") 2>&1
rm -f "$LOG"; say "rig $S, booting $TITLE"
timeout 1500 bash "$T/watch.sh" "$UPD" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
wl "$JOINED" 900 || { say "FAIL boot"; tail -3 "$O/boot.out"; exit 3; }
sleep 20; say "up"
[ $K = looney ] && COIN=$(python3 "$T/sw.py" --list | awk '/coin/{print $1; exit}')      # its list is there once it is up
COIN=${COIN:-coin}
for k in $(seq 12); do
    tap $COIN; sleep 1.3; tap $COIN; sleep 1.3; tap $START; sleep 9
    act plunge; sleep 4; grep -qaiE "$BALL|ball 1 of player" "$LOG" && break
done > /dev/null 2>&1
say "a game is on (try $k)"
if [ -n "$HITS" ]; then
    put() { set_ "$1" "$2" < /dev/null > /dev/null 2>&1; sleep "${3:-1.5}"; }
    sed -n 's/^SW=\*|//p' "$O/stage.txt" | tr -d '\r' | tr ' ' '\n' > "$O/all.txt"
    while IFS=: read -r s d; do put "$s" $((1 - d)) 0.1; done < "$O/all.txt"
    set -- $(sed -n 's/^SW=//p' "$O/stage.txt" | tr -d '\r' | head -1 | cut -d'|' -f2); A=${1%:*}; AD=${1#*:}; B=${2:-}; WANT="any idle runs one any"
    sleep 2; put "$A" "$AD"; put "$A" $((1 - AD))                       # not running
    for k in 1 2 3 4; do tap "$HIT" > /dev/null 2>&1; wl 'DROP says: runs' 5 && break; done
    put "$A" "$AD"
    [ -n "$B" ] && { put "${B%:*}" "${B#*:}"; WANT="$WANT one any"; put "${B%:*}" $((1 - ${B#*:})); }
    put "$A" $((1 - AD))
    if [ -n "$DOWN" ]; then
        follow & FP=$!
        wl 'DROP: drop targets, coil .*: (asked )?down$' 25 || { grep -a DROP "$LOG" | tail -20; say "FAIL it knocked nothing down"; exit 4; }
        sleep 3
    fi
    grep -a 'DROP' "$LOG" | cut -c1-170 | tail -45
    GOT=$(grep -aoE 'DROP says: [a-z]+' "$LOG" | cut -d' ' -f3 | tr '\n' ' ' | sed 's/ $//')
    [ "$GOT" = "$WANT" ] || { say "FAIL it said: $GOT; not: $WANT"; exit 4; }
    say "OK $GOT"; exit 0
fi
if [ -n "$STATES" ]; then
    put() { set_ "$1" "$2" < /dev/null > /dev/null 2>&1; }
    said() { grep -aoE 'state( =)? [0-9]+' "$LOG" | grep -oE '[0-9]+$' | tail -1; }
    see() { local i; for i in $(seq 24); do [ "$(said)" = "$1" ] && { say "$2: $1"; return 0; }; sleep 0.25; done
            say "FAIL $2: it says $(said), not $1"; BAD=1; }
    sed -n 's/^SW=\*|//p' "$O/stage.txt" | tr -d '\r' | tr ' ' '\n' > "$O/all.txt"
    set -- $(sed -n 's/^SW=//p' "$O/stage.txt" | tr -d '\r' | head -1 | cut -d'|' -f2); ALL=$(grep -c : "$O/all.txt"); BAD=; n=0
    UPS=$(printf '1%.0s' "$@"); TS=; sleep 2
    for k in 1 2 3 4; do tap "$HIT" > /dev/null 2>&1; wl 'DROP: runs|DROP says: runs' 5 && break; done
    sleep 2; F=$(said); say "as the machine left them, no target touched: $F"       # every switch must be known by now
    case $F in ''|*0*) say "FAIL a target nobody touched is not known"; BAD=1 ;; esac
    while IFS=: read -r s d; do put "$s" $((1 - d)); sleep 0.1; done < "$O/all.txt"
    see "11$UPS" "all up"
    for s in "$@"; do
        n=$((n + 1)); TS=${TS}4; put "${s%:*}" "${s#*:}"; G=2; [ $n = $# ] && G=4; A=2; [ $n = $ALL ] && A=4
        # a game may stand a finished bank up itself within the second (Predator): all up is right too, and one goes down again
        [ $n = $# ] && [ $n -gt 1 ] && { sleep 1.5; [ "$(said)" = "11$UPS" ] && { say "the game stood the whole bank up itself: 11$UPS"; put "${1%:*}" "${1#*:}"; continue; }; }
        see "$G$A$TS${UPS:$n}" "target $n of $# down"
    done
    follow & FP=$!; sleep 1
    tap "$HIT" > /dev/null 2>&1; see "11$UPS" "stood up by the mode"
    wl 'drop targets, coil .*: (asked )?up$|DROP: coil .* pulsed' 4
    grep -a 'DROP' "$LOG" | cut -c1-170 | tail -45
    grep -aqE 'drop targets, coil .*: (asked )?up$|DROP: coil .* pulsed' "$LOG" || { say "FAIL no coil stood them up"; BAD=1; }
    [ -z "$BAD" ] && say "OK" || { say "FAIL"; exit 4; }
    exit 0
fi
grep '^up' "$O/units.txt" | while IFS='|' read -r way coil val sws; do     # one target of each down, as a ball does
    s=${sws%% *}; set_ "$s" $((1 - val)) < /dev/null > /dev/null 2>&1; say "target $s of $coil is down"
done
[ $K = pb ] || { follow & FP=$!; }
sleep 1.5
for k in 1 2 3 4; do tap "$HIT" > /dev/null 2>&1; wl 'asks up' 5 && break; [ $k = 2 ] && act plunge > /dev/null 2>&1; done
wl 'DROP( over|: ended) ' 45; sleep 1
bash "$T/shot.sh" "$O/end.png" main > /dev/null 2>&1
grep -aE 'DROP' "$LOG" | cut -c1-170 | tail -45
n=$(grep -acE 'DROP: drop targets, coil .*: (already |asked )?(up|down)$' "$LOG"); w=$(grep -ac '^up' "$O/units.txt"); [ -n "$DOWN" ] && w=$((w + 3))
grep -aqE 'not (up|down) after|left alone' "$LOG" && { say "FAIL a target did not move"; exit 4; }
[ "$n" -ge "$w" ] || { say "FAIL $n of $w answers"; exit 4; }
say "OK $n answers"; exit 0
