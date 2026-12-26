#!/bin/bash
# proof_pad2491.sh <title> <overlays dir> [build]     (as root in WSL; proof_pad2491_stage.py made the overlay)
# PAD-2491 on one game's rig, hidden and muted: two ordinary modes (no game_type) with a score_table each. An ordinary game
# of two players: player 1 plays both modes, player 2 the first one. At its end each player types initials once, each table
# shows once with the new place lit, then both turn up in attract. The game is killed and started again: the places are
# read back, and a third, lower run goes in below them. PRACTICE=1 plays a practice game first, which posts nothing.
# BoF needs BOF_KEYS in the environment.
set -u
TK=$1; A=$2/$TK; BUILD=${3:-}
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2491-$TK
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
. "$A/names.sh"
case $TK in
    bj) KIND=unity; COIN=90; START=87; FL=86; FR=80 ;;
    h78|ultraman) KIND=unity; COIN=56; START=87; FL=81; FR=80 ;;
    looney) KIND=unity; COIN=90; START=87; FL=86; FR=80 ;;
    rm|ac) KIND=rm ;;
    houdini) KIND=ap; UPD="$I/AP/houdini-gamecode_21.10.25.pkg" ;;
    bbq) KIND=ap; UPD="$I/AP/bbq-gamecode_24.07.04.pkg" ;;
    hw) KIND=ap; UPD="$I/AP/hotwheels-gamecode_21.10.24.pkg" ;;
    predator) KIND=pb; UPD="$I/Pinball Brothers/pbpp_predator_game_1_0_1.upd" ;;
    tbl) KIND=dp; UPD=${DP_IMG:-} ;;
    dune) KIND=bof; UPD="$I/BoF/dune.fun"; FL=8; FR=22 ;;
    labyrinth) KIND=bof; UPD="$I/BoF/lab.fun"; FL=15; FR=22 ;;
    winchester) KIND=bof; UPD="$I/BoF/winchester.fun"; FL=8; FR=21 ;;
esac
rm -f "$A"/*.png "$A/proof.txt"; mkdir -p "$A"
exec > >(tee "$A/proof.txt") 2>&1
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 1 360); do S=$(bash "$L" take --any "$WHO" "proof $TK" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 10; done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 PADMODES_DIR=$A/pad SPK_PAD_OVERLAY=$A/pad BOF_PAD_OVERLAY=$A/pad
case $KIND in
    unity) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log; [ $TK = looney ] && LOG=$SPK_RIG/tmp/pad_modes.log
           RUN=(bash "$T/run_game.sh" "$BUILD"); STORE=$SPK_ROOT/nv$S ;;
    rm) T=$W/tools/spooky_emu/proc; . "$T/sppath.sh"; LOG=$SPP_RIG/game/$([ $TK = ac ] && echo code || echo RickAndMorty)/pad/padmodes.log
        RUN=(bash "$T/run_game.sh" "${BUILD:-rm_20220902}"); STORE=$SPP_RIG ;;
    ap) T=$W/tools/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log; RUN=(bash "$T/watch.sh" "$UPD"); STORE=$AP_RIG ;;
    dp) T=$W/tools/dp_emu; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log; RUN=(bash "$T/watch.sh" "$UPD"); [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD"); STORE=$DP_RIG
        export PADMODES_DIR=$A/modes; dp_clear_rig ;;    # last run's folder goes first: the seeder writes into the new one
    pb) T=$W/tools/pb_emu; . "$T/pbpath.sh"; LOG=$PB_RIG/vm/padvm.log; export PADVM_DIR=$A/pad
          RUN=(bash "$T/watch.sh" "$UPD"); STORE=$PB_ROOT/nv$S ;;
    bof) T=$W/tools/bof_emu; export BOF_TITLE=$TK; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
         RUN=(bash "$T/watch.sh" "$UPD"); STORE=$BOF_ROOT/home/$TK ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "proof $TK" >/dev/null 2>&1; done ) & KEEP=$!
done_() { cp "$LOG" "$A/runtime.log" 2>/dev/null; bash "$T/killgame.sh" >/dev/null 2>&1; [ -f "$T/stop.sh" ] && bash "$T/stop.sh" >/dev/null 2>&1
          [ -n "${KEPT:-}" ] && rm -rf "$KEPT"
          kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1; }
trap done_ EXIT
cd "$T"
sw() {    # sw <coin|start|plunge|drain|SHOT|START|AT|QUIET|WIZ>: one tap
    local n=$1 i=$1; case $1 in SHOT|START|AT|QUIET|WIZ|HOLD) eval "n=\$N_$1 i=\$I_$1" ;; esac
    [ "$1" = START_BTN ] && n=start
    case $KIND in
        unity) case $1 in tilt) python3 sw.py $([ $TK = h78 ] && echo 85 || echo 84) pulse 200 ;; coin) python3 sw.py $COIN pulse 200 ;; start) python3 sw.py $START pulse 200 ;; plunge|drain) python3 sw.py "$1" ;; *) python3 sw.py "$i" pulse 200 ;; esac ;;
        rm) case $1 in tilt) bash sw.sh tap tilt 200 ;; coin) bash sw.sh tap coin1 150 ;; start) bash sw.sh tap startButton 200 ;; plunge) bash sw.sh tap $([ $TK = ac ] && echo launchBallButton || echo launchBall) 200 ;; drain) bash sw.sh drain ;; *) bash sw.sh tap "$n" 150 ;; esac ;;
        ap) case $1 in tilt) python3 sw.py tilt tap 200 ;; coin) python3 sw.py coin1 tap 150; sleep 0.4; python3 sw.py coin1 tap 150 ;; start) python3 sw.py startButton tap 200 ;; plunge) python3 sw.py shooter open ;; drain) bash ctl.sh drain ;; *) python3 sw.py "$n" tap 200 ;; esac ;;
        dp) case $1 in tilt) python3 sw.py tilt tap 200 ;; coin) python3 sw.py credit1 tap 150 ;; start) python3 sw.py startButton tap 200 ;; plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
               drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;; *) python3 sw.py "$n" tap 200 ;; esac ;;
        pb) case $1 in coin) bash ctl.sh tap 5 ;; start) bash ctl.sh tap 10 ;; plunge) bash ctl.sh tap 18; sleep 1.5; bash ctl.sh tap 18; sleep 1; bash ctl.sh plunge ;; drain) bash ctl.sh drain ;; tilt) bash ctl.sh tap 11 ;; *) bash ctl.sh tap "$i" ;; esac ;;
        bof) case $1 in coin) bash ctl.sh tap 0 150 ;; start) bash ctl.sh tap 14 200 ;; plunge) bash ctl.sh tap 20 200; sleep 1; bash ctl.sh plunge ;; drain) bash ctl.sh drain ;; tilt) bash ctl.sh tap 13 200 ;; *) bash ctl.sh tap "$i" 200 ;; esac ;;
    esac >/dev/null 2>&1
}
fl() {    # fl <l|r|both> <1|0>
    local s; for s in l r; do [ "$1" = $s ] || [ "$1" = both ] || continue
        case $KIND in
            unity) [ $s = l ] && k=$FL || k=$FR; python3 sw.py $k "$([ $2 = 1 ] && echo on || echo off)" ;;
            rm) [ $s = l ] && k=flipperLwL || k=flipperLwR; bash sw.sh sw $k $2 ;;
            ap) [ $s = l ] && k=flipperLwL || k=flipperLwR; python3 sw.py $k "$([ $2 = 1 ] && echo close || echo open)" ;;
            dp) [ $s = l ] && k=flipperLwL || k=flipperLwR; python3 sw.py $k "$([ $2 = 1 ] && echo down || echo up)" ;;
            pb) [ $s = l ] && k=8 || k=16; bash ctl.sh sw $k $2 ;;
            bof) [ $s = l ] && k=$FL || k=$FR; bash ctl.sh sw $k $2 ;;
        esac >/dev/null 2>&1; done; }
tap() { fl "$1" 1; sleep 0.25; fl "$1" 0; sleep "${2:-0.8}"; }
shot() { bash shot.sh "$A/$1.png" >/dev/null 2>&1 && say "picture $1" || say "NO PICTURE $1"; }
n() { wc -l < "$LOG" 2>/dev/null || echo 0; }
mark() { M=$(n); say "== $*"; }
got() { tail -n +$((M + 1)) "$LOG" | grep -a -v -E "lamps:|show" | cut -c1-230 | head -"${1:-14}" | sed 's/^/    /'; }
wl() { local i; for i in $(seq 1 $(($2 * 2))); do tail -n +$((M + 1)) "$LOG" 2>/dev/null | grep -a -q -E "$1" && return 0; sleep 0.5; done; say "NOT SEEN in $2 s: $1"; return 1; }
ballend() {    # drains (tilting first where the ball save would serve it back) until the log has <regex>
    local k; for k in 1 2 3 4 5 6 7; do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "$1" && return 0; sw drain; sleep 5; [ $k -gt 2 ] && { sw plunge; sleep 2; sw SHOT; sleep 1; }; done; wl "$1" 5; }

rec() {    # rec <name> <seconds>: the hidden screen at its real speed, in the background
    local d b; d=$(cat "$(dirname "$(ls "$AP_RIG/display" "$DP_RIG/display" "$SPK_RIG/display" "$SPP_RIG/display" "$PB_RIG/display" "$BOF_RIG/display" 2>/dev/null | head -1)")/display")
    b=$(python3 -c 'import struct,sys; print("%dx%d" % struct.unpack(">II", open(sys.argv[1],"rb").read(24)[16:]))' "$A/ready.png")
    local ns=; [ $KIND = rm ] && ns="nsenter -t $(spp_pid ns) -n"        # that rig's display is in its own network namespace
    $ns ffmpeg -y -loglevel error -f x11grab -framerate 25 -video_size "$b" -i "$d+0,0" -t "$2" -c:v libx264 -preset ultrafast -crf 16 "$A/$1.mp4" < /dev/null & REC=$!; }
: "${AP_RIG:=/none}" "${DP_RIG:=/none}" "${SPK_RIG:=/none}" "${SPP_RIG:=/none}" "${PB_RIG:=/none}" "${BOF_RIG:=/none}" "${BOF_HOME:=/none}"

keep_disk() {    # P-ROC rigs copy the game's folder anew at every start; a machine keeps it: the next start is from a copy with this one's scores
    local root cache base f
    case $KIND in
        rm) root=$SPP_RIG/game/$([ $TK = ac ] && echo code || echo RickAndMorty) cache=$SPP_CACHE base=${BUILD:-rm_20220902} ;;
        ap) root=$AP_RIG/game cache=$AP_CACHE base=$(basename "$(ls -d "$AP_CACHE/${TK}_"* | head -1)") ;;
        dp) rm -rf "$A/keep"; mkdir -p "$A/keep"; cp -p "$DP_RIG"/pad_scores_* "$A/keep/" && say "kept on the disk: $(cd "$A/keep" && echo *)"; return ;;
        pb) cp -p "$PB_RIG"/vm/pad_scores_* "$A/pad/" && say "kept on the disk: $(cd "$PB_RIG/vm" && echo pad_scores_*)"; return ;;
        *) return ;;
    esac
    KEPT=$cache/pad2491_$TK; rm -rf "$KEPT"; mkdir -p "$KEPT"; cp -al "$cache/$base" "$KEPT/$base"
    (cd "$root" && find . -name 'pad_scores_*') | while read -r f; do
        mkdir -p "$KEPT/$base/$(dirname "$f")"; cp -p --remove-destination "$root/$f" "$KEPT/$base/$f"; say "kept on the disk: $f"; done
    RUN=(bash "$T/run_game.sh" "$KEPT/$base"); }
KEPT=
gone() { grep -a -c "entered as" <(tail -n +$((M + 1)) "$LOG"); }
files() { find "$STORE" -name 'pad_scores_*' 2>/dev/null | sort | while read -r f; do say "file $(basename "$f"): $(grep -v '^#' "$f" | tr '\n' ';' | cut -c1-200)"; done; }
boot() {
    rm -f "$LOG"; timeout 600 "${RUN[@]}" > "$A/boot.out" 2>&1; say "started, rc $?"
    M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|score tables: |PADMODES" 150 || { tail -5 "$A/boot.out" | cut -c1-200; exit 3; }
    [ $KIND = dp ] && wl "the game has loaded" 180
    wl "score tables: " 30; grep -a -E "score table|refused|SKIPPED|skipped|rror" "$LOG" | head -8 | cut -c1-220 | sed 's/^/    /'; sleep 14; }
mode() { sw "$1"; sleep 1.5; for _ in $(seq 1 "$2"); do sw SHOT; sleep 0.8; done; }    # mode <its switch> <shots>
nextball() {    # drains until the log says the next ball started for <who>
    local k; for k in $(seq 1 12); do [ $KIND = ap ] && { sw plunge; sleep 1.5; }; sw drain
        for _ in $(seq 1 12); do sleep 1; tail -n +$((M + 1)) "$LOG" | grep -a -q -i -E "ball.*start.*$1|$1.*ball.*start|ball [0-9] of $1" && break 2; done; sw plunge; sleep 1.5; sw SHOT; sleep 1; done; sleep 4; }
over() {    # drains ball after ball until the game's end asks for the first initials
    local k last=0; for k in $(seq 1 $([ $KIND = bof ] && echo 80 || echo 45)); do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "score table: player" && return 0
        [ $KIND = ap ] && { sw plunge; sleep 1.5; }    # a ball drained out of the shooter lane leaves its switch closed: Houdini then serves no more
        sw drain; sleep 5; tail -n +$((M + 1)) "$LOG" | grep -a -q -E "score table: player" && return 0
        [ $k -gt 6 ] && [ $((k % 3)) = 0 ] && { sw tilt; sleep 1; sw tilt; sleep 1; sw tilt; sleep 4; sw drain; sleep 4; }    # a ball a feature holds
        if [ $KIND = bof ] && tail -n +$((M + 1)) "$LOG" | grep -a -q "ball 3 of 3, player ${PL:-2}"; then    # the game's own initials come first there
            last=$((${last:-0} + 1)); shot "end$last"
            [ $last -gt 5 ] && for _ in 1 2 3 4; do wl "score table: player" 2 >/dev/null && return 0; bash ctl.sh tap 20 200; done; fi    # Action picks a letter there and, unlike Start, never begins a new game
        sw plunge; sleep 2; sw SHOT; sleep 1; done; wl "score table: player" 20; }
letters() {    # letters <rights before the first letter>: right n times, then both flippers three times
    local k; for k in $(seq 1 "$1"); do tap r; done; tap both 0.9; tap both 0.9; tap both 0.9; }
type_in() {    # type_in <picture> <rights>
    [ $TK = houdini ] || [ $KIND = dp ] && sleep 9; sleep 1; shot "$1"; local b=$(gone); letters "$2"
    # a game whose end sequence held the page back missed some of those: take letters until this entry is in
    for _ in $(seq 1 $([ $KIND = rm ] && echo 90 || echo 25)); do [ "$(gone)" -gt "$b" ] && break; sleep 1.2; [ "$(gone)" -gt "$b" ] && break; tap both 0.9; done
    for _ in $(seq 1 10); do [ "$(gone)" -gt "$b" ] && break; sleep 0.5; done; say "entries so far: $(gone)"; }

say "=== PAD-2491 $TK, slot $S (hidden, muted)"
find "$STORE" \( -name 'pad_scores_*runner*' -o -name 'pad_scores_*chaser*' \) -delete 2>/dev/null; rm -f "$A"/pad/pad_scores_*       # this proof's tables of an earlier run
boot; shot ready
if [ "${PRACTICE:-0}" = 1 ]; then
mark "a practice game on RUNNER"
for _ in 1 2 3; do fl both 1; sleep 2.4; fl both 0; wl "menu OPEN" 4 && break; sleep 6; done
tap r; shot practice_menu; sw start; sleep 9; sw plunge; sleep 3; mode SHOT 2; sleep 1; shot practice
for k in 1 2 3 4 5 6; do wl "practice game is over|the practice game|game_ended|game event game_over" 1 >/dev/null && break; sw drain; sleep 6; done; sleep 45; got 12; say "tables after practice:"; files
fi
mark "an ordinary game, two players: player 1 plays RUNNER (3 shots) and CHASER (2)"
for _ in 1 2 3 4 5 6; do sw coin; sleep 0.6; done; sw start; sleep 7; sw start; sleep 2; sw plunge; sleep 4
mode START 3; shot mode1; sleep 9; mode AT 2; sleep 9; got 16
mark "player 2 plays RUNNER (1 shot)"; nextball "player 2"; sw plunge; sleep 4; mode START 1; sleep 10; got 10
mark "the game ends"; over; rec initials 45; got 8
type_in letters1 2; [ "$(tail -n +$((M + 1)) "$LOG" | grep -a -o -E "score table: player [0-9]+'s [0-9]+ makes place" | awk '{print $4}' | sort -u | wc -l)" -gt 1 ] && type_in letters2 0
wl '"RUNNER" shown|"CHASER" shown' 15; sleep 1.5; shot table1; OLD=$M; M=$(n); wl 'shown \(' 25; sleep 1.5; shot table2; M=$OLD; got 14; tail -n +$((M + 1)) "$LOG" | grep -a "shown (" | cut -c1-160 | sed 's/^/    /'; files
sleep 12; mark "the tables in attract"; wl 'shown \(' 70; sleep 1.5; shot attract1; M=$(n); wl 'shown \(' 70; sleep 1.5; shot attract2; wait ${REC:-} 2>/dev/null
mark "power off, power on"; keep_disk; bash "$T/killgame.sh" >/dev/null 2>&1; [ -f "$T/stop.sh" ] && bash "$T/stop.sh" >/dev/null 2>&1; cp "$LOG" "$A/runtime1.log"; sleep 3
[ $KIND = dp ] && { dp_clear_rig; ( until [ -d "$DP_RIG/game" ]; do sleep 0.05; done; cp -p "$A"/keep/* "$DP_RIG/" ) & }
boot; files
mark "the tables in attract after the restart"; wl 'shown \(' 90; sleep 1.5; shot restarted
mark "one player, a lower run of RUNNER (2 shots)"; for _ in 1 2 3; do sw coin; sleep 0.6; done; sw start; sleep 9; sw plunge; sleep 4; mode START 2; sleep 10
PL=1 over; got 8; type_in letters3 1; wl '"RUNNER" shown' 15; sleep 1.5; shot table3; got 10; files
say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"; grep -a -i -E 'exception|traceback|script error' "$LOG" | sort | uniq -c | head -5 | cut -c1-250
say "=== done"
