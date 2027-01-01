#!/bin/bash
# status.sh - one key=value per line about this slot's rig (the same keys as the other rigs' status.sh):
#   wsl=1  running=0|1  title= title_name= build= pid= rss_kb= uptime_s= slot= attract=0|1
#   balls=<trough>/<shooter>/<in play> frames= display= visible=0|1 window=<w>x<h> switches=<count>
#   switches_json=<file> leds_lit= paused=0|1 mods=1 (Try it's program) summary=<one line for a person>
. "$(dirname "$0")/pedpath.sh"
echo "wsl=1"
if ! ped_game_alive; then
    echo "running=0"
    echo "summary=rig $PED_SLOT: stopped"
    exit 0
fi
P=$(ped_game_pid)
B=$(basename "$(cat "$PED_RIG/build" 2>/dev/null)")
echo "running=1"
echo "title=$(cat "$PED_RIG/title" 2>/dev/null)"
echo "title_name=$PED_TITLE"
echo "build=${B%~project*}"
echo "pid=$P"
echo "rss_kb=$(awk '/^VmRSS/ {print $2}' "/proc/$P/status" 2>/dev/null)"
echo "uptime_s=$(ps -o etimes= -p "$P" 2>/dev/null | tr -d ' ')"
echo "slot=$PED_SLOT"
rig_rewind_line "$PED_RIG"
V=0; [ -n "$(ped_slot_pids 'cgcview\.py')" ] && V=1
echo "display=$([ $V = 1 ] && echo "${PED_DISPLAY:-:0}")"
echo "visible=$V"
echo "window=$(cat "$PED_RIG/window" 2>/dev/null)"
[ -f "$PED_RIG/switches.json" ] && echo "switches_json=$PED_RIG/switches.json"
echo "mods=$(cat "$PED_RIG/mods" 2>/dev/null)"
PAD_SLOT=$PED_SLOT bash "$PED_TOOLS/ctl.sh" state 2>/dev/null | python3 -c '
import json, sys
try:
    s = json.load(sys.stdin)
    b = s["balls"]
    lit = sum(1 for c in s["lights"].values() if any(c))
    print("attract=%d" % (lit > 0))
    print("balls=%d/%d/%d" % (b["trough"], b["shooter"], b["in_play"]))
    print("frames=%d" % s["frames"])
    print("switches=%d" % len(s["switches"]))
    print("leds_lit=%d" % lit)
    print("paused=%d" % s["paused"])
except (ValueError, KeyError):
    pass'
echo "summary=rig $PED_SLOT: running $B"
