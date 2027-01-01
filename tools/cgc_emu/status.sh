#!/bin/bash
# status.sh - one key=value per line about this slot's rig (the same keys as
# the other rigs' status.sh, so an Emulate tab can read it):
#   wsl=1  running=0|1  title= title_name= build= pid= rss_kb= uptime_s=
#   slot= attract=0|1 balls=<trough>/<shooter>/<in play> frames=
#   display= visible=0|1 window=<w>x<h> (the picture window) switches=<count>
#   switches_json=<file> leds_lit= paused=0|1 mods=<loaded mode libraries>
#   saves_mtime=<when the save states last changed>
#   summary=<one line for a person>
. "$(dirname "$0")/cgcpath.sh"
echo "wsl=1"
# when the save states last changed, so the app lists them again only then
echo "saves_mtime=$(find "$CGC_SAVES" -mindepth 2 -maxdepth 2 -printf '%T@\n' 2>/dev/null | sort -rn | head -1)"
if ! cgc_game_alive; then
    echo "running=0"
    echo "summary=rig $CGC_SLOT: stopped"
    exit 0
fi
P=$(cgc_game_pid)
B=$(cat "$CGC_RIG/build" 2>/dev/null)
T=$(cat "$CGC_RIG/title" 2>/dev/null)
echo "running=1"
echo "title=$T"
echo "title_name=$(python3 "$CGC_TOOLS/cgctitles.py" get "$T" title)"
echo "build=$(basename "$B")"
echo "pid=$P"
echo "rss_kb=$(awk '/^VmRSS/ {print $2}' "/proc/$P/status" 2>/dev/null)"
echo "uptime_s=$(ps -o etimes= -p "$P" 2>/dev/null | tr -d ' ')"
echo "slot=$CGC_SLOT"
rig_rewind_line "$CGC_RIG"
A=0
grep -q '^lamps ' "$CGC_RIG/state" 2>/dev/null && ! grep -q '^lamps 0000000000000000$' "$CGC_RIG/state" && A=1
echo "attract=$A"
python3 "$CGC_TOOLS/sw.py" state 2>/dev/null | python3 -c '
import json, sys
try:
    s = json.load(sys.stdin)
except ValueError:
    sys.exit()
b = s["balls"]
print("balls=%d/%d/%d" % (b["trough"], 1 if b["shooter"] else 0, b["in_play"]))
print("frames=%d" % s["frames"])'
V=0; [ -n "$(cgc_slot_pids 'cgcview\.py')" ] && V=1
echo "display=$([ $V = 1 ] && echo "${CGC_DISPLAY:-:0}")"
echo "visible=$V"
echo "window=$(cat "$CGC_RIG/window" 2>/dev/null)"
[ -f "$CGC_RIG/switches.json" ] && echo "switches_json=$CGC_RIG/switches.json"
echo "mods=$(cd "$CGC_RIG/mods" 2>/dev/null && ls | tr '\n' ' ')"
PAD_SLOT=$CGC_SLOT bash "$CGC_TOOLS/ctl.sh" state 2>/dev/null | python3 -c '
import json, sys
try:
    s = json.load(sys.stdin)
    print("switches=%d" % len(s["switches"]))
    print("leds_lit=%d" % sum(1 for c in s["lights"].values() if any(c)))
    print("paused=%d" % s["paused"])
except (ValueError, KeyError):
    pass'
echo "summary=rig $CGC_SLOT: running $(basename "$B"), lamps $([ $A = 1 ] && echo lit || echo dark)"
