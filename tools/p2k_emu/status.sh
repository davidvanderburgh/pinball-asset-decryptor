#!/bin/bash
# status.sh - one key=value per line about this slot's rig (the same keys as the other rigs' status.sh):
#   wsl=1  running=0|1  title= title_name= build= pid= rss_kb= uptime_s= slot= attract=0|1 (it got as far as attract
#   mode)  balls=<trough>/<shooter>/<in play>  display= visible=0|1  switches_json=<file>
#   flash=0|1 (0: the zip had no sound flash, so the game is silent)
#   speakers=off|playing|dropped (dropped: the relay can't reach the PC's speakers)
#   summary=<one line for a person>
. "$(dirname "$0")/p2kpath.sh"
echo "wsl=1"
if ! p2k_game_alive; then
    echo "running=0"
    echo "summary=rig $P2K_SLOT: stopped"
    exit 0
fi
P=$(p2k_game_pid)
B=$(basename "$(cat "$P2K_RIG/build" 2>/dev/null)")
V=$(cat "$P2K_RIG/visible" 2>/dev/null)
echo "running=1"
echo "title=$(cat "$P2K_RIG/title" 2>/dev/null)"
echo "title_name=$(cat "$P2K_RIG/name" 2>/dev/null)"
echo "build=$B"
echo "pid=$P"
echo "rss_kb=$(awk '/^VmRSS/ {print $2}' "/proc/$P/status" 2>/dev/null)"
echo "uptime_s=$(ps -o etimes= -p "$P" 2>/dev/null | tr -d ' ')"
echo "slot=$P2K_SLOT"
echo "attract=$([ -f "$P2K_RIG/ready" ] && echo 1 || echo 0)"
echo "visible=${V:-0}"
echo "flash=$(p2k_has_flash "$(cat "$P2K_RIG/build" 2>/dev/null)" && echo 1 || echo 0)"
case "$(grep ' pulse: ' "$P2K_RIG/audio.log" 2>/dev/null | tail -1)" in
    *": playing on "*) echo "speakers=playing" ;;
    "") echo "speakers=off" ;;
    *) echo "speakers=dropped" ;;
esac
echo "display=$([ "$V" = 1 ] && echo "${P2K_DISPLAY:-:0}")"
[ -f "$P2K_RIG/switches.json" ] && echo "switches_json=$P2K_RIG/switches.json"
sed -n 's/.*"trough": \([0-9]*\), "shooter": \([0-9]*\), "in_play": \([0-9]*\).*/balls=\1\/\2\/\3/p' \
    "$P2K_RIG/balls.json" 2>/dev/null
echo "summary=rig $P2K_SLOT: running $B"
