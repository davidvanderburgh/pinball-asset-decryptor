#!/bin/bash
# PAD-2488 rig proof: proof_pad2488.sh <staged game dir> <image[|update]> [<boot minutes>]  (root, PAD-Runtime; hidden, muted)
# The overlay is one proof_pad2488_stage.py made. Two boots on one rig slot:
#   1. the clock is inside the hours: the row Off (its default) changes nothing; PAD's page turns it On: the volume
#      drops at once; a game fires KNOCK's and SHAKE's coils (held back); the end time passes: the volume is back, the
#      coils fire.
#   2. the row is still On after the restart, before the hours: the coils fire; the start time passes: quiet again.
set -u
D=$1; IFS="|" read -ra IMGS <<< "$2"; MIN=${3:-3}; NAME=$(basename "$D")
W=${PROOF_W:-$(cd "$(dirname "$0")/.." && pwd)}
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2488
. "$D/env.sh"
PROOF=$D/proof.txt; : > "$PROOF"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "quiet hours $NAME" 2>/dev/null | sed -n 's/^slot=//p')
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
( while sleep 60; do bash "$L" use "$S" "$WHO" "quiet hours $NAME" >/dev/null 2>&1 || true; done ) &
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
# the sound card's own volume tool, which the rig has not got: this one writes down what it is asked
if [ "${NAME%%_*}" = ap ]; then
    [ -n "${QH_NS:-}" ] || { bash "$L" release "$S" "$WHO" >/dev/null 2>&1; kill $KEEP; trap - EXIT
        QH_NS=1 exec unshare -m --propagation private bash "$0" "$@"; }
    AMX=$D/amixer; rm -rf "$AMX"; mkdir -p "/run/$WHO-$S/up" "/run/$WHO-$S/work"
    mount -t overlay overlay -o "lowerdir=/usr/local/bin,upperdir=/run/$WHO-$S/up,workdir=/run/$WHO-$S/work" /usr/local/bin
    AMXLOG=/var/tmp/$WHO-amixer-$S.log; : > "$AMXLOG"; chmod 666 "$AMXLOG"
    printf '#!/bin/sh\necho "$(date +%%H:%%M:%%S) $*" >> %s\n' "$AMXLOG" > /usr/local/bin/amixer
    chmod 755 /usr/local/bin/amixer
fi
PAT='quiet hours|KNOCK: coil|SHAKE: coil|KNOCK.*start|SHAKE.*start|Traceback'
N0=1
show() { tail -n +"$N0" "$(log_file)" 2>/dev/null | grep -a -i -E "$PAT" | cut -c1-170 | sed 's/^/    log: /' | tee -a "$PROOF"
         N0=$(( $(wc -l < "$(log_file)" 2>/dev/null || echo 0) + 1 ))
         [ -n "${AMXLOG:-}" ] && { sed 's/^/    amixer: /' "$AMXLOG" | tee -a "$PROOF"; : > "$AMXLOG"; }; }
hm() { date -d "$1" +%H:%M; }
boot() {          # boot <start> <end>
    if [ "${NAME%%_*}" = pb ]; then              # its file has the times in minutes, and the places after them
        sed -i -E "s/^quiet_hours -?[0-9]+ -?[0-9]+/quiet_hours $((10#${1%:*} * 60 + 10#${1#*:})) $((10#${2%:*} * 60 + 10#${2#*:}))/" "$D/$CFG_REL"
        [ -n "${KEPT:-}" ] && cp "$D/kept.cfg" "$PADVM_DIR/pad_settings.cfg"
    else sed -i "s/^quiet_hours *=.*/quiet_hours = $1 $2/" "$D/$CFG_REL"; fi
    say "=== boot, $(grep ^quiet_hours "$D/$CFG_REL")"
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
game() {
    local k
    say "a game starts"
    for k in 1 2 3 4; do sw coin; sleep 1.2; done
    sw start; sleep "${SERVE:-20}"
    [ "$NAME" = spooky_tcm ] && { sw actionButton; sleep 6; sw actionButton; sleep 8; }     # past its character select
    sw plunge; sleep 4
}
coils() { say "$1: KNOCK's and SHAKE's switches"; [ -n "$SW1" ] && { sw "$SW1"; sleep 4; sw "$SW2"; sleep 4; }; show; }
until_hm() { while [ "$(date +%H:%M)" != "$1" ]; do sleep 1; done; sleep 6; }
rm -f $(find "$(store)" \( -name pad_settings.cfg -o -name pad_saved.progress \) 2>/dev/null)

E1=$(hm "+$((MIN + 3)) minutes")
boot "$(hm '-2 minutes')" "$E1"
say "row Off, inside the hours: nothing above changed the volume"
opened=0
for k in 1 2 3 4 5; do
    flip l on; flip r on; sleep 6; flip l off; flip r off; sleep 1.2
    grep -a -i -q "settings page" "$(log_file)" && { opened=1; break; }
    say "page not open yet (try $k)"; sleep 8
done
[ $opened = 1 ] || { say "FAIL: the settings page never opened"; tail -5 "$D/boot.out" | tee -a "$PROOF"; exit 3; }
bash "$T/shot.sh" "$D/page.png" >/dev/null 2>&1
tap r; flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 5
say "the page turned the row On"; show
game; coils "inside the hours"
until_hm "$E1"; say "the end time has passed"; show
coils "after the hours"
f=$(find "$(store)" -name pad_settings.cfg 2>/dev/null | head -1); say "saved ${f##*/}: $(grep -a quiet "$f" 2>/dev/null)"
KEPT=$f; [ -n "$f" ] && cp "$f" "$D/kept.cfg"
cp "$(log_file)" "$D/game1.log" 2>/dev/null
stopgame

S2=$(hm "+$((MIN + 2)) minutes")
boot "$S2" "$(hm "+$((MIN + 20)) minutes")"
game; coils "before the hours, the row On after the restart"
until_hm "$S2"; say "the start time has passed"; show
coils "inside the hours"
cp "$(log_file)" "$D/game2.log" 2>/dev/null
say "PROOF DONE"
