#!/bin/bash
# status.sh - this slot's run as key=value lines (run as root: the game's
# state is read out of its memory), the same keys as the other rigs':
#   wsl=1  running=0|1  title= title_name= build=<name> pid= rss_kb= uptime_s=
#   slot= attract=0|1  state=attract|game|search|<n>  credits=<n>
#   xfers=<board exchanges>  cab_reads=<cabinet bus reads>  closed=<switches>
#   balls=<trough>/<shooter>/<in play>  display= visible=0|1 window=<w>x<h>
#   switches=<count> switches_json=<file> leds_lit= paused=0|1  summary=
. "$(dirname "$0")/cgcpfpath.sh"
echo "wsl=1"
if ! cgcpf_game_alive; then
    echo running=0
    echo "summary=rig $CGCPF_SLOT: stopped"
    exit 0
fi
P=$(cgcpf_game_pid)
B=$(basename "$(cat "$CGCPF_RIG/build" 2>/dev/null)")
echo running=1
echo "title=pf"
echo "title_name=Pulp Fiction (CGC)"
echo "build=$B"
echo "pid=$P"
echo "rss_kb=$(awk '/^VmRSS/ {print $2}' "/proc/$P/status" 2>/dev/null)"
echo "uptime_s=$(ps -o etimes= -p "$P" 2>/dev/null | tr -d ' ')"
echo "slot=$CGCPF_SLOT"
s=$(cgcpf_peek $CGCPF_STATE_ADDR)
A=0
case "$s" in 1) s=attract A=1 ;; 2) s=game A=1 ;; 4) s=search A=1 ;; esac
echo "attract=$A"
echo "state=$s"
echo "credits=$(cgcpf_peek $CGCPF_CREDITS_ADDR)"
python3 "$CGCPF_TOOLS/sw.py" state | python3 -c '
import json, sys
s = json.load(sys.stdin)
print("xfers=%d" % s["xfers"])
print("cab_reads=%d" % s["cab_reads"])
print("closed=%s" % ",".join(s["closed"]))'
V=0; [ -n "$(cgcpf_slot_pids 'cgcview\.py')" ] && V=1
echo "display=$([ $V = 1 ] && echo "${CGC_DISPLAY:-:0}")"
echo "visible=$V"
echo "window=$(cat "$CGCPF_RIG/window" 2>/dev/null)"
[ -f "$CGCPF_RIG/switches.json" ] && echo "switches_json=$CGCPF_RIG/switches.json"
PAD_SLOT=$CGCPF_SLOT bash "$CGCPF_TOOLS/ctl.sh" state 2>/dev/null | python3 -c '
import json, sys
try:
    s = json.load(sys.stdin)
    b = s["balls"]
    print("balls=%d/%d/%d" % (b["trough"], b["shooter"], b["in_play"]))
    print("switches=%d" % len(s["switches"]))
    print("leds_lit=%d" % sum(1 for c in s["lights"].values() if any(c)))
    print("paused=%d" % s["paused"])
except (ValueError, KeyError):
    pass'
echo "summary=rig $CGCPF_SLOT: running $B, $s"
