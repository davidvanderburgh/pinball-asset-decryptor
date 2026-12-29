#!/bin/bash
# proof_pad2629_makers.sh ap|dp|rm|godot|unity|bof <stage dir> <out dir> <server port> <switch 1> <switch 2>
# A challenge of the week on a Spooky, BoF, AP or DP rig (one slot, hidden, muted), over three boots.  PAD-Runtime, as root.
#   1. this week: the first mode starts, the second waits, the run is on the board, the attract card says so
#   2. the server's clock a week ahead: the other way round, and the card names last week's winner
#   3. the server off: the machine's own week again, its scores from the kept file
# BoF needs BOF_KEYS (the app's title_keys()) in the environment, never on the command line.
# The stage dir is proof_pad2629_stage.py's.  LABEL, UPD, BT: another title than the first of its kind.
set -u
KIND=$1; ST=$2; O=$3; PORT=$4; ONE=$5; TWO=$6
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2629
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"; NSF=
mkdir -p "$O"; rm -f "${O:?}"/*.png "${O:?}/state.json"; exec > >(tee "$O/run.txt") 2>&1
S=
for k in $(seq 240); do
    S=$(bash "$L" take --any "$WHO" "weekly boards $KIND" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] && [ "$S" != 0 ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$ST/pad PADMODES_DIR=$ST/pad
case $KIND in
    unity) T=$W/tools/spooky_emu; UPD=${UPD:-$IM/Spooky/code_H78.pkg}; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log ;;
    godot) T=$W/tools/spooky_emu; UPD=${UPD:-$IM/Spooky/2025.10.08.looney}; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log ;;
    rm)  T=$W/tools/spooky_emu; UPD="$IM/Spooky/rm-gamecode-20220902.pkg"; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"
         LOG=$SPP_RIG/game/RickAndMorty/pad/padmodes.log; NSF=$SPP_RIG/ns.pid ;;
    ap)  T=$W/tools/ap_emu; UPD="$IM/AP/houdini-gamecode_21.10.25.pkg"; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log ;;
    dp)  T=$W/tools/dp_emu; UPD="$IM/Dutch Pinball/TBL-v1.15.zip"; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log
         export PADMODES_DIR=$ST/modes
         # DP_BUILD=<folder with assets/, 1.15/ and version> plays that build; without it the image must be cached
         IMG="/mnt/e/D-drive backup 2026-12-23/Pinball/TBL/justin_img/TBL_justin_113_v10.img"
         [ -n "$DP_BUILD" ] || [ "$(cat "$DP_CACHE/TBL_justin_113_v10/source")" = "$IMG $(stat -c '%s %Y' "$IMG")" ] || { echo "the image is not cached"; exit 4; } ;;
    bof) T=$W/tools/bof_emu; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log; BT=${BT:-dune}; UPD=${UPD:-$IM/BoF/$BT.fun}
         export BOF_TITLE=$BT BOF_PAD_OVERLAY=$ST/pad ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "weekly boards $KIND" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=
down() { bash "$T/killgame.sh"; [ $KIND = rm ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"; kill $WP; } > /dev/null 2>&1
off() { cp "$LOG" "$O/last.log"; down; kill $KEEP $SRV; bash "$L" release "$S" "$WHO"; }
trap 'off > /dev/null 2>&1; echo RUN-DONE' EXIT
say() { echo "[$(date +%T)] $*"; }
swn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$ST/switches.json" "$1"; }
sw() {           # sw coin|start|plunge|drain|tilt|<a switch>
    cd "$T"; case $KIND-$1 in
        rm-coin) bash proc/sw.sh tap coin1 150 ;; rm-start) bash proc/sw.sh tap startButton 200 ;;
        rm-plunge) bash proc/sw.sh tap launchBall 200 ;; rm-drain) bash proc/sw.sh drain ;;
        rm-*) bash proc/sw.sh tap "$1" 150 ;;
        unity-coin|unity-start|unity-plunge|unity-drain|unity-tilt|godot-coin|godot-start|godot-plunge|godot-tilt) python3 sw.py "$1" ;;
        godot-drain) for k in 12 20 28 12 20 18 12; do python3 sw.py $k pulse 150; sleep 0.5; done; python3 sw.py drain ;;
        unity-*|godot-*) python3 sw.py "$(swn "$1")" pulse 600 ;;
        ap-coin) python3 sw.py coin1 tap 150; sleep 0.5; python3 sw.py coin1 tap 150 ;;
        ap-start|dp-start) python3 sw.py startButton tap 200 ;;
        ap-plunge|ap-drain) bash ctl.sh "$1" ;;
        dp-coin) python3 sw.py credit1 tap 150 ;;
        dp-plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
        dp-drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;;
        ap-*|dp-*) python3 sw.py "$1" tap 200 ;;
        bof-coin) bash ctl.sh tap "$(swn coin_1)" 150 ;;
        bof-plunge) bash ctl.sh tap "$(swn launch)" 200; sleep 1; bash ctl.sh plunge ;;
        bof-drain) bash ctl.sh drain ;;
        bof-*) bash ctl.sh tap "$(swn "$1")" 200 ;;
    esac > /dev/null 2>&1; }
count() { local c; c=$(grep -acE "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
wl() { local i; for i in $(seq $(($2 * 4))); do [ "$(count "$1")" -gt "${3:-0}" ] && return 0; sleep 0.25; done; return 1; }
shot() { if [ $KIND = rm ]; then bash "$T/proc/shot.sh" "$O/$1.png"; else bash "$T/shot.sh" "$O/$1.png"; fi > /dev/null 2>&1; }
no() { shot fail; say "FAIL $*"; grep -a "weekly challenge\|mode boards\|KAIJU\|KING" "$LOG" | tail -12 | cut -c1-200; exit 3; }
serve() {
    local in=; [ -n "$NSF" ] && in="nsenter -t $(cat "$NSF") -n"
    $in python3 "$W/scripts/proof_pad2604_server.py" "$ST" "$PORT" "$O/offset" "$O/state.json" >> "$O/server.out" 2>&1 < /dev/null & SRV=$!
}
boot() {
    rm -f "$LOG"; [ -n "$NSF" ] && rm -f "$NSF"
    say "rig $S, boot $1"; [ -z "$NSF" ] && [ "$1" != 3 ] && serve
    if [ $KIND = dp ]; then set -- "$IMG" "$UPD"; else set -- "$UPD"; fi
    local go=watch.sh; [ -n "$DP_BUILD" ] && { go=run_game.sh; set -- "$DP_BUILD"; }
    timeout 2400 bash "$T/$go" "$@" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
    wl 'PadRuntime added|PadModes joined|joined the game' 900 || no "boot: $(tail -2 "$O/boot.out")"
}
week() { wl "weekly challenge: week [0-9]+ has $1" "${2:-90}" || no "the week's mode is not $1"; say "$(grep -a "weekly challenge: week" "$LOG" | tail -1 | sed 's/.*weekly/weekly/')"; }
card() {         # the attract card, once it says $2
    local n i; n=$(count 'attract item 1 up')
    wl 'attract item 1 up: text card' 240 "$n" || no "no attract card"
    sleep 2; shot "$1"; sleep 2; shot "$1b"; say "card: $(grep -a 'attract item 1 up' "$LOG" | tail -1 | sed 's/.*up: //')"
}
play() {         # play <the week's switch> <the waiting one> <the week's mode> <the waiting mode>
    local k b p; p=$(count 'posted to the board|its best run of')
    for k in $(seq 24); do sw coin; sleep 1.5; sw start; sleep 6; [ "$(count 'ball_started|ball start|game start|game_start')" -gt 0 ] && break; done
    sleep 4; sw plunge; sleep 5
    for k in 1 2 3 4; do sw "$2"; sleep 2; [ "$(count "$4.*waits for its week")" -gt 0 ] && break; done
    [ "$(count "$4.*waits for its week")" -gt 0 ] || no "$4 was not refused"
    say "refused: $(grep -a "$4.*waits for its week" "$LOG" | tail -1 | cut -c1-160)"; shot "$5_refused"
    for k in 1 2 3 4; do sw "$1"; sleep 2; [ "$(count "$3.*(start|begin)")" -gt 0 ] && break; done
    [ "$(count "$3.*(start|begin)")" -gt 0 ] || no "$3 did not start"
    shot "$5_playing"; for k in 1 2 3 4 5; do sw "$1"; sleep 1; done; sleep 14
    say "played: $(grep -a "$3" "$LOG" | tail -1 | cut -c1-160)"
    for b in $(seq $([ $KIND = bof ] && echo 14 || echo 8)); do
        [ "$(count 'posted to the board')" -gt 0 ] && break
        sw plunge; sleep 5
        [ $KIND = dp ] && { for k in leftSling rightSling leftJet rightJet spinner; do sw $k; sleep .4; done; sleep 1; }
        for k in 1 2 3 4; do sw tilt; sleep "${TILT_GAP:-$([[ $KIND = [ad]p || $KIND = bof ]] && echo 4.5 || echo 1.6)}"; done; sleep 4
        for k in 1 2 3 4 5; do sw drain; sleep 3; [ "$(count 'posted to the board')" -gt 0 ] && break; done
        sleep $([ $KIND = unity ] && echo 14 || echo 4)
        # Dune asks for initials after its last ball: A, then END, one to the left of it.  Then a wait: Start after the game over starts a game
        [ $KIND = bof ] && [ "$(count 'last_ball')" -gt 0 ] && ! wl 'posted to the board' 6 && { sw start; sleep 1.5; sw flipper_button_ll; sleep 1.5; sw start; wl 'posted to the board' 20; }
    done
    wl 'posted to the board' 30 || no "the run was not posted"
    say "$(grep -a 'posted to the board' "$LOG" | tail -1 | cut -c1-200)"
}
K="KAIJU RUSH"; R="KING'S LAST RANSOM"
echo 0 > "$O/offset"; : > "$O/server.out"
boot 1; [ -n "$NSF" ] && serve; week "$K"; card week1_before; sleep 5
play "$ONE" "$TWO" "$K" "$R" week1; sleep 8; card week1_after; cp "$LOG" "$O/week1.log"
down; kill $SRV; sleep 3
echo 604800 > "$O/offset"
boot 2; [ -n "$NSF" ] && serve; week "$R" 120; wl "last week's winner is" 60 || no "no winner"; say "$(grep -a "last week's winner is" "$LOG" | tail -1 | sed 's/.*weekly/weekly/')"
card week2_before; play "$TWO" "$ONE" "$R" "$K" week2; cp "$LOG" "$O/week2.log"
down; kill $SRV; SRV=; sleep 3
boot 3; week "$K"; card server_off; cp "$LOG" "$O/week3.log"
say "script errors: $(cat "$O"/week*.log "$O/boot.out" | grep -aciE 'SCRIPT ERROR|Parse Error|Traceback')"
say "PASS $KIND"
