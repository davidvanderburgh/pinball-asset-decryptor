#!/bin/bash
# see_over_game.sh <maker> press | plunge | log <mode name>
#
# PAD-2289, "See it in the game" on the makers whose games play the app's file as a small mode at
# ball start (pinball_decryptor/webui/see_over_game.py): coin up and press Start on the running
# rig, launch the ball, and count the mode's STARTED lines in the runtime's own log.
#   @@loaded 0|1    the mode runtime has written a log
#   @@started <n>   how often the mode has started
#   @@sound <n>, @@clip <n>   on Stern, how often the mode's own sound or clip went out
# <maker>: bof pb spooky ap dp jjp spike3.
# PAD_SLOT picks the rig, as for every rig script.
HERE="$(cd "$(dirname "$0")" && pwd)"
maker="$1"; act="$2"; name="$3"
S="${PAD_SLOT:-0}"

ctl() { bash "$HERE/${maker}_emu/ctl.sh" "$@"; }
sw() { python3 "$HERE/${maker}_emu/sw.py" "$@"; }

s3() { python3 "$HERE/spike3_emu/s3press.py" "$1" "$S" "${@:2}"; }

jjp_steps() {
    local f; f="$(mktemp)"
    printf '%s\n' "$@" > "$f"
    python3 "$HERE/jjp_emu/jjpdrive.py" "$f"
    rm -f "$f"
}

logs() {
    case "$maker" in
        bof) echo "${BOF_ROOT:-/var/tmp/pad_bof}/rig$S/pad/pad_modes.log" ;;
        pb) echo "${PB_ROOT:-/var/tmp/pad_pb}/rig$S/vm/padvm.log" ;;
        ap) echo "${AP_ROOT:-/var/tmp/pad_ap}/rig$S/padmodes.log" ;;
        dp) echo "${DP_ROOT:-/var/tmp/pad_dp}/rig$S/vm/padmodes.log" ;;
        spooky)
            local r="${SPK_ROOT:-/var/tmp/pad_spooky}/rig$S"
            ls "$r/logs/padunity.log" "$r/tmp/pad_modes.log" \
                "${SPK_PROC_ROOT:-/var/tmp/pad_spkproc}/rig$S"/game/*/pad/padmodes.log 2>/dev/null ;;
        spike3) echo "/var/tmp/pad-s3/slot$S/connectivity.up/dump/mode.log" ;;
        jjp) (cd "$HERE/jjp_emu" && python3 -c 'import jjpslot; print(jjpslot.jail() + "/jjpe/temp/jjpmodes.log")') ;;
    esac
}

case "$act" in
    press)
        case "$maker" in
            bof) ctl tap 0; sleep 0.4; ctl tap 0; sleep 0.8; ctl tap 14 ;;
            pb) sw tap coin; sleep 0.4; sw tap coin; sleep 0.8; sw tap start ;;
            spooky) sw coin; sleep 0.4; sw coin; sleep 0.8; sw start ;;
            ap) sw coin1; sleep 0.4; sw coin1; sleep 0.8; sw startButton ;;
            dp) sw 3; sleep 0.4; sw 3; sleep 0.8; sw startButton ;;       # 3 is the coin on every build's keyboard map
            spike3) s3 gamesetup; s3 coin 4; sleep 0.8; s3 sw "START BUTTON" ;;
            jjp) jjp_steps "press dswitch_coin_1" "press dswitch_coin_1" "press dswitch_start" ;;
        esac ;;
    plunge)
        case "$maker" in
            bof) ctl plunge; ctl tap 20 ;;
            pb) sw plunge ;;
            spooky) sw launch; sleep 0.5; sw plunge ;;
            ap | dp) ctl plunge ;;
            spike3) s3 plunge ;;
            jjp) jjp_steps "plunge" ;;
        esac ;;
    log)
        loaded=0; n=0; own=0; clips=0
        while IFS= read -r f; do
            [ -s "$f" ] || continue
            loaded=1
            c="$(grep -aicE "(^|[^A-Za-z0-9])$name\"?:? start(ed| [(0-9])" "$f")"
            n=$((n + ${c:-0}))
            # Stern's runtime also says whether the mode's own sound went out
            c="$(awk -v n="$name" 'BEGIN { n = tolower(n) " start" } { l = tolower($0) }
                 index(l, n) { on = 1 } on && l ~ /own sound: start .* played/ && l !~ /not played/ { k++ }
                 END { print k + 0 }' "$f")"
            own=$((own + ${c:-0}))
            # ... and that its clip was started, which is at the mode's end (plugins/see_over_game.py)
            c="$(awk -v n="$name" 'BEGIN { n = tolower(n) " start" } { l = tolower($0) }
                 index(l, n) { on = 1 } on && l ~ /clip ".*" played \(mode end/ { k++ }
                 END { print k + 0 }' "$f")"
            clips=$((clips + ${c:-0}))
        done < <(logs)
        echo "@@loaded $loaded"
        echo "@@started $n"
        echo "@@sound $own"
        echo "@@clip $clips" ;;
    *) echo "see_over_game.sh <maker> press | plunge | log <mode name>" >&2; exit 2 ;;
esac
exit 0
