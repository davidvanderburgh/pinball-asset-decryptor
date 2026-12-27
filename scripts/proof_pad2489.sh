#!/bin/bash
# PAD-2489 rig proof: proof_pad2489.sh <staged game dir> <image[|update]> <words> [<seconds of play>]  (root, PAD-Runtime; hidden, muted)
# The overlay is one proof_pad2489_stage.py made: captions on and NO custom mode. <words> is the captions.cfg
# proof_pad2489_words.py wrote. The row is Off at first: callouts play and nothing shows. PAD's page turns it On, a game
# plays, and each caption is photographed; a restart keeps the row.
set -u
D=$1; IFS="|" read -ra IMGS <<< "$2"; WORDS=$3; PLAY=${4:-60}; NAME=$(basename "$D")
W=${PROOF_W:-$(cd "$(dirname "$0")/.." && pwd)}
L=$W/tools/spike2_emu/riglock.sh
WHO=${PROOF_WHO:-PAD-2489}
# PAD-2578: REC=1 records the game's screen at real speed (rec.mp4): a stand-in ffmpeg on the PATH sees which display and
# area the rig's own shot.sh asks for, and films the same. WORDS_FROM: read the words again once the first boot has
# unpacked the game.
if [ -n "${REC:-}" ]; then
    mkdir -p "$D/bin"
    cp "$W/scripts/proof_pad2578_rec.sh" "$D/bin/ffmpeg"
    chmod 755 "$D/bin/ffmpeg"; export PATH="$D/bin:$PATH"
fi
. "$D/env.sh"
PROOF=$D/proof.txt; : > "$PROOF"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "captions $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { say "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
SPK=""
case $NAME in
    ap_*)     T=$W/tools/ap_emu; . "$T/appath.sh"; export PADMODES_DIR=$D/$PAD_REL ;;
    dp_*)     T=$W/tools/dp_emu; . "$T/dppath.sh"; export PADMODES_DIR=$D/$PAD_REL/modes ;;
    spooky_rm|spooky_ac) SPK=proc; T=$W/tools/spooky_emu; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    spooky_*) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    bof_*)    T=$W/tools/bof_emu; . "$T/bofpath.sh"; export BOF_TITLE=${NAME#bof_} BOF_PAD_OVERLAY=$D/$PAD_REL ;;
    pb_predator) T=$W/tools/pb_emu; . "$T/pbpath.sh"; PBR=$PB_RIG; export PADVM_DIR=$D/$PAD_REL ;;
    pb_*)     T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; PBR=$PBIO_RIG; export PADVM_DIR=$D/$PAD_REL ;;
esac
log_file() {
    case $NAME in
        ap_*) echo "$AP_RIG/padmodes.log" ;; dp_*) echo "$DP_RIG/vm/padmodes.log" ;;
        spooky_*) if [ -n "$SPK" ]; then ls "$SPP_RIG"/game/*/pad/padmodes.log 2>/dev/null | head -1
                  else ls -t "$SPK_RIG/tmp/pad_modes.log" "$SPK_RIG/logs/padunity.log" 2>/dev/null | head -1; fi ;;
        bof_*) echo "$BOF_RIG/pad/pad_modes.log" ;; pb_*) echo "$PBR/vm/padvm.log" ;;
    esac
}
store() {
    case $NAME in
        ap_*) echo "$AP_RIG" ;; dp_*) echo "$DP_RIG" ;; bof_*) echo "$BOF_ROOT/home/${NAME#bof_}" ;; pb_*) echo "$PBR/vm" ;;
        spooky_*) [ -n "$SPK" ] && echo "$SPP_RIG" || echo "$SPK_ROOT/nv$S" ;;
    esac
}
( while sleep 60; do bash "$L" use "$S" "$WHO" "captions $NAME" >/dev/null 2>&1 || true; done ) &
KEEP=$!
stopgame() {
    [ -n "$SPK" ] && bash "$T/proc/killgame.sh" >/dev/null 2>&1
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$T/stop.sh" >/dev/null 2>&1; sleep 2
}
cleanup() { stopgame; kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1; }
trap cleanup EXIT
sw() {            # sw <name|coin|start|plunge>: a tap
    case $NAME in
        ap_*) case $1 in coin) set -- coin1 ;; start) set -- startButton ;; plunge) python3 "$T/sw.py" shooter open; return ;; esac
              python3 "$T/sw.py" "$1" ;;
        dp_*) case $1 in coin) set -- credit1 ;; start) set -- startButton ;;
                  plunge) python3 "$T/sw.py" shooterLane down; sleep 1; python3 "$T/sw.py" launchButton; sleep 1
                          python3 "$T/sw.py" shooterLane up; return ;; esac
              python3 "$T/sw.py" "$1" ;;
        spooky_*) if [ -n "$SPK" ]; then
                case $1 in coin) set -- coin1 ;; start) set -- startButton ;; plunge) set -- launchBall ;; esac
                bash "$T/proc/sw.sh" tap "$1" 150
            else case $1 in coin|start|plunge) (cd "$T" && python3 sw.py "$1") ;; *) (cd "$T" && python3 sw.py "$1" pulse 200) ;; esac; fi ;;
        bof_*) case $1 in
                coin) bash "$T/ctl.sh" tap "$COIN" 150 ;; start) bash "$T/ctl.sh" tap "$START" 200 ;;
                plunge) bash "$T/ctl.sh" tap "$LAUNCH" 200; sleep 1; bash "$T/ctl.sh" plunge ;;
                *) bash "$T/ctl.sh" tap "$1" 200 ;; esac ;;
        pb_*) case $1 in coin) set -- "$COIN" ;; start) set -- "$START" ;; plunge) bash "$T/ctl.sh" plunge; return ;; esac
              bash "$T/ctl.sh" tap "$1" ;;
    esac >/dev/null 2>&1
}
flip() {          # flip l|r on|off
    local n
    case $NAME in
        ap_*|dp_*) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            [ "${NAME%%_*}" = dp ] && { [ "$1" = l ] && n=${FLIP_L:-flipperLwL} || n=${FLIP_R:-flipperLwR}; }
            (cd "$T" && python3 sw.py "$n" "$(if [ "${NAME%%_*}" = dp ]; then [ "$2" = on ] && echo down || echo up
                                              else [ "$2" = on ] && echo close || echo open; fi)") ;;
        spooky_*) if [ -n "$SPK" ]; then [ "$1" = l ] && n=flipperLwL || n=flipperLwR
                bash "$T/proc/sw.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)"
            elif [ -n "${FLIP_L:-}" ]; then [ "$1" = l ] && n=$FLIP_L || n=$FLIP_R; (cd "$T" && python3 sw.py "$n" "$2")
            else (cd "$T" && python3 sw.py "${1}flip" "$2"); fi ;;
        bof_*|pb_*) [ "$1" = l ] && n=$FLIP_L || n=$FLIP_R; bash "$T/ctl.sh" sw "$n" "$([ "$2" = on ] && echo 1 || echo 0)" ;;
    esac >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 0.9; }
PAT='captions:|Traceback|FAIL'
N0=1
show() { tail -n +"$N0" "$(log_file)" 2>/dev/null | grep -a -i -E "$PAT" | cut -c1-150 | head -${1:-8} | sed 's/^/    log: /' | tee -a "$PROOF"
         N0=$(( $(wc -l < "$(log_file)" 2>/dev/null || echo 0) + 1 )); }
cp "$WORDS" "$(dirname "$D/$CFG_REL")/captions.cfg"
boot() {
    say "=== boot, $(grep ^captions "$D/$CFG_REL"), $(wc -l < "$WORDS") callouts have words"
    local lg; lg=$(log_file); [ -n "$lg" ] && rm -f "$lg"
    [ -n "${KEPT:-}" ] && ( for _ in $(seq 1 3000); do      # some rigs lay the game folder afresh: a machine keeps the file
        [ -d "${KEPT%/*}" ] && [ ! -e "$KEPT" ] && { cp "$D/kept.cfg" "$KEPT"; chmod 666 "$KEPT"; break; }; sleep 0.1; done ) &
    timeout 1500 bash "$T/watch.sh" "${IMGS[@]}" > "$D/boot.out" 2>&1 < /dev/null
    say "watch.sh rc=$?"
    for _ in $(seq 1 100); do
        grep -q -a -E 'PadRuntime added|PadModes joined|joined the game|timer_lock|modes: ' "$(log_file)" 2>/dev/null && break
        sleep 3
    done
    N0=1; sleep 15; show
}
game() {          # game <shots>: a game, and a picture each time a new caption shows
    local k n=0 was now end s hits=
    say "a game starts"
    was=$(caps)
    for k in 1 2 3 4; do sw coin; sleep 1.2; done
    sw start; end=$(( $(date +%s) + PLAY ))
    if [ -n "${REC:-}" ] && [ "$1" -gt 0 ]; then
        REC_FILE=1 REC_SECS=$PLAY REC_OUT=$D/rec.mp4 bash "$SHOT" "$D/start.png" >/dev/null 2>&1; echo "    rec from $(date +%T.%N | cut -c1-10)" | tee -a "$PROOF"
    fi
    ( sleep "${SERVE:-20}"; [ "$NAME" = spooky_tcm ] && { sw actionButton; sleep 6; sw actionButton; sleep 8; }; sw plunge; sleep 4
      while [ "$(date +%s)" -lt $end ]; do for s in $SWS; do [ "$(date +%s)" -lt $end ] || break; sw "$s"; sleep "${GAP:-1.5}"; done; done ) &
    hits=$!
    while [ "$(date +%s)" -lt $end ]; do
        now=$(caps)
        if [ "$now" != "$was" ] && [ $n -lt "$1" ]; then
            was=$now; n=$((n + 1)); sleep 0.3
            echo "    cap$n.png: $(date +%T.%1N) $(grep -a "captions: " "$(log_file)" | tail -1 | cut -c12-130)" | tee -a "$PROOF"
            bash "$SHOT" "$D/cap$n.png" >/dev/null 2>&1
        fi
        sleep 0.1
    done
    wait $hits
}
caps() { grep -a "captions: " "$(log_file)" 2>/dev/null | grep -a -v -c "the row is"; }
SHOT=$T/shot.sh; [ -n "$SPK" ] && SHOT=$T/proc/shot.sh
rm -f $(find "$(store)" \( -name pad_settings.cfg -o -name pad_saved.progress \) 2>/dev/null)
boot
[ -z "${REC:-}" ] && { PLAY_=$PLAY; PLAY=30; game 0; PLAY=$PLAY_; }
say "row Off (its default): a game started and no caption showed"; show
stopgame
if [ -n "${WORDS_FROM:-}" ]; then
    IFS=: read -ra WF <<< "$WORDS_FROM"; python3 "$W/scripts/proof_pad2489_words.py" "$WORDS" "${WF[@]}"
    cp "$WORDS" "$(dirname "$D/$CFG_REL")/captions.cfg"
fi
boot
opened=0
for k in 1 2 3 4 5; do
    flip l on; flip r on; sleep 6; flip l off; flip r off; sleep 1.2
    grep -a -i -q "settings page: OPEN\|page.*open" "$(log_file)" && { opened=1; break; }
    say "page not open yet (try $k)"; sleep 8
done
[ $opened = 1 ] || { say "FAIL: the settings page never opened"; tail -5 "$D/boot.out" | tee -a "$PROOF"; exit 3; }
bash "$SHOT" "$D/page.png" >/dev/null 2>&1
tap r; sleep 0.5; bash "$SHOT" "$D/page_on.png" >/dev/null 2>&1
flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 5
say "the page turned the row On"; show
game "${SHOTS:-8}"; show 40
f=$(find "$(store)" -name pad_settings.cfg 2>/dev/null | head -1)
say "saved ${f##*/}: $(grep -a cap "$f" 2>/dev/null | tr '\n' ';')"
KEPT=$f; [ -n "$f" ] && cp "$f" "$D/kept.cfg"
cp "$(log_file)" "$D/game1.log" 2>/dev/null
stopgame
if [ -z "${ONCE:-}" ]; then boot; say "after the restart, the row above is as it was left"; fi
say "PROOF DONE"
