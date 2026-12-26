#!/bin/bash
# PAD-2517: the mode that came in a mod pack (proof_pad2517_stage.py), played on the makers proof_pad2517.sh does not
# drive. Root in Ubuntu, hidden and muted:
#   proof_pad2517_more.sh jjp <staged dir> <Title.iso>            the JJP rig (exit 2 = not this key's title)
#   proof_pad2517_more.sh cgc <staged dir> <Installer.img>        its own CGC_ROOT, a rig slot
#   proof_pad2517_more.sh s1  <staged dir> <card .iso>  its own S1_WORK, a rig slot
set -u
KIND=$1; D=$2; SRC=$3; WHO=PAD-2517
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; PROOF=$D/proof.txt; : > "$PROOF"
. "$D/env.sh"
say() { echo "$(date +%T) $*" | tee -a "$PROOF"; }
export PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
slot() {
    for _ in $(seq 60); do S=$(bash "$L" take --any "$WHO" "received mode, $KIND" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
    [ -n "$S" ] || { say "no free rig"; exit 1; }
    export PAD_SLOT=$S; ( while sleep 60; do bash "$L" use "$S" "$WHO" "received mode, $KIND" >/dev/null 2>&1; done ) & KEEP=$!
}
free() { kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1; }

if [ "$KIND" = jjp ]; then
    T=$W/tools/jjp_emu; unset PAD_AUDIO JJP_PULSE
    bash "$T/jjplock.sh" take "$WHO" "a received mode on $LABEL" || exit 75
    done_jjp() { bash "$T/killgame.sh" >/dev/null 2>&1; hostname Eagle; bash "$T/jjplock.sh" release "$WHO" >/dev/null 2>&1; }
    trap done_jjp EXIT
    export JJP_ISO=$SRC; . "$T/padpath.sh"
    LOG=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')/jjpe/temp/jjpmodes.log
    bash "$T/mount.sh" "$SRC" > "$D/mount.log" 2>&1 || { say "mount failed: $(tail -1 "$D/mount.log")"; exit 3; }
    JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$D/jjpmodes.so" bash "$T/buildmods.sh" > "$D/build.log" 2>&1
    [ -f "$D/jjpmodes.so" ] || { say "build failed: $(tail -1 "$D/build.log")"; exit 5; }
    export JJP_MODS_SO=$D/jjpmodes.so JJP_MODS_DIR=$D/$PAD_REL
    bash "$T/killgame.sh" >/dev/null 2>&1; hostname Eagle
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$D/watch.log" 2>&1; hostname Eagle
    PID=
    for _ in $(seq 60); do
        PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break
        grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null && break; sleep 2
    done
    sleep 5
    if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "$LABEL did not run: $(grep -m1 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log)"; exit 2
    fi
    say "$LABEL up, pid $PID"
    printf '%s\n' "wait game state 2 -> 4 300" "sleep 30" "autodrain 0" "press dswitch_coin_1" "sleep 1" "press dswitch_coin_1" \
        "sleep 1" "press dswitch_start" 'wait game state \d+ -> 5 90' "sleep 3" "plunge" "sleep 6" "press $START" "sleep 2" \
        "shot $D/mode.png" "sleep 18" > "$D/steps.txt"
    (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$D/steps.txt") > "$D/drive.log" 2>&1; say "drive rc=$?"
    cp "$LOG" "$D/game.log"
elif [ "$KIND" = cgc ]; then
    T=$W/tools/cgc_emu; export CGC_ROOT=/var/tmp/pad2517_cgc; slot; . "$T/cgcpath.sh"
    trap 'bash "$T/killgame.sh" >/dev/null 2>&1; free' EXIT
    B=$(bash "$T/prepare.sh" "$SRC" 2>"$D/prepare.log" | sed -n 's/^build=//p' | tail -1); say "slot $S, unpacked: $B"
    [ -n "$B" ] || { tail -3 "$D/prepare.log"; exit 3; }
    rm -rf /var/tmp/pad2517_mods; bash "$T/buildmods.sh" "$D/$PAD_REL" "$B" /var/tmp/pad2517_mods > "$D/build.log" 2>&1 || { say "build failed: $(tail -2 "$D/build.log")"; exit 5; }
    LOG=$CGC_RIG/tmp/pad_vm/rules.log
    PAD_MODS=/var/tmp/pad2517_mods CGC_AUDIO_FILE=/dev/null bash "$T/run_game.sh" "$B" > "$D/run.log" 2>&1 < /dev/null; say "run_game rc=$?"
    sw() { python3 "$T/sw.py" "$@" >/dev/null; }
    sleep 5; sw coin 4; sleep 2; sw tap start 150; sleep 8; sw plunge; sleep 5
    ID=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' "$T/modes/ports/$LABEL.json" "$START")
    sw tap "$ID" 150; sleep 2; bash "$T/shot.sh" "$D/mode.png" >/dev/null 2>&1; sleep 18
    cp "$LOG" "$D/game.log"
else
    export S1_WORK=/var/tmp/pad2517_s1work PAD_AUDIO=0 S1_PIVOT=1; slot; trap free EXIT
    mkdir -p "$S1_WORK"
    if [ ! -s "$S1_WORK/game/image.bin" ]; then      # the card unpacked whole: an old unpacked copy can lack image.bin
        bash "$W/tools/spike1_emu/start.sh" "$SRC" > "$D/unpack.log" 2>&1; bash "$W/tools/spike1_emu/stop.sh" >/dev/null 2>&1
        [ -s "$S1_WORK/game/image.bin" ] || { say "unpack failed: $(tail -2 "$D/unpack.log")"; exit 3; }
    fi
    ID=$(python3 -c 'import json,sys; i=json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]]; print(i // 64, i % 64)' "$W/tools/padvm/s1/ports/$LABEL.json" "$START")
    say "slot $S, $START = node and input $ID"
    S1_START=$ID S1_SHOT=$ID S1_SHOTS=1 bash "$W/tools/padvm/s1/proof_modes.sh" "$D/$PAD_REL" "$D" mode 2>&1 | tee -a "$PROOF"
    cp "$D/mode_padvm.log" "$D/game.log" 2>/dev/null
fi
grep -a -i 'pack proof\|rror' "$D/game.log" | cut -c1-220 | sed 's/^/    log: /' | tee -a "$PROOF"
say "PROOF DONE"
