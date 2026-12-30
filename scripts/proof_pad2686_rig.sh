#!/bin/bash
# proof_pad2686_rig.sh <out dir> <port> - the TV page's moments from a maker other than Stern, as root in WSL: American
# Pinball's Houdini on a rig slot of its own (hidden, muted) is turned on twice.  The first time one player plays a game,
# the second time two do, for more points.  Every post is in <out>/1/server.jsonl and <out>/2/server.jsonl;
# scripts/shot_pad2686.py plays them into the pages.  A game that calls itself number 1 both times is the point of it.
set -u
OUT=$1; PORT=$2; WHO=PAD-2686
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; T=$W/tools/ap_emu
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/AP/houdini-gamecode_21.10.25.pkg"
say() { echo "$(date +%H:%M:%S) $*"; }
for r in 1 2; do
    mkdir -p "$OUT/$r/src"
    python3 - "$W" "$OUT/$r" "$PORT" "$r" <<'PY' || exit 1
import os, sys
root, out, port_no, run = sys.argv[1:]
for p in (("tools", "proc_modes"), ()):
    sys.path.insert(0, os.path.join(root, *p))
import mkprocmodes as mk
port, src, pad = mk.load_port("houdini-21.10.25"), os.path.join(out, "src"), os.path.join(out, "pad")
open(os.path.join(src, "title.cfg"), "w").write("game = %s\n" % port.get("game", "houdini-21.10.25"))
open(os.path.join(src, "1_big.mode"), "w").write("name = BIG\nstart = leftSling\nshots = rightSling spinner leftInlane\n"
                                                 "points = %d\nseconds = 60\ncomplete = 0\ncomplete_points = 0\n" % (3000000 * int(run)))
mk.stage(src, pad, port)
open(os.path.join(pad, "modes", "scorefeed.cfg"), "w").write(
    "feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (port_no, port["title"]))
PY
done
S=
for k in $(seq 100); do
    S=$(bash "$L" take --any "$WHO" "moments on ap" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
. "$T/appath.sh"; LOG=$AP_RIG/padmodes.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "moments on ap" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=
off() { bash "$T/killgame.sh"; bash "$T/stop.sh"; kill $SRV $WP; }
trap 'off > /dev/null 2>&1; kill $KEEP; bash "$L" release "$S" "$WHO" > /dev/null 2>&1' EXIT
tap() { (cd "$T" && python3 sw.py "$1" tap "${2:-150}") > /dev/null 2>&1; }
wl() { local i; for i in $(seq $(($2 * 4))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.25; done; return 1; }
balls() { local c; c=$(grep -ac "ball starting (ball" "$LOG"); echo "${c:-0}"; }
over() { grep -qa "score feed: game 1 posted" "$LOG"; }
for r in 1 2; do
    O=$OUT/$r; rm -f "$LOG" "$O/server.jsonl"
    export SPK_PAD_OVERLAY=$O/pad PADMODES_DIR=$O/pad
    python3 "$W/scripts/proof_pad2466_server.py" "$PORT" "$O" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
    say "slot $S: turned on, time $r"
    timeout 2400 bash "$T/watch.sh" "$UPD" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
    wl 'PadModes joined' 900 || { say "FAIL boot: $(tail -2 "$O/boot.out")"; exit 3; }
    sleep 15
    for k in $(seq 24); do tap coin1; sleep 0.5; tap coin1; sleep 1.5; tap startButton 200; sleep 8; [ "$(balls)" -gt 0 ] && break; done
    [ "$(balls)" -gt 0 ] || { say "FAIL no game started"; exit 3; }
    [ $r = 2 ] && { tap coin1; sleep 0.5; tap coin1; sleep 1.5; tap startButton 200; sleep 2; }
    for b in $(seq 24); do
        n=$(balls); bash "$T/ctl.sh" plunge > /dev/null 2>&1; sleep 5
        # player 1 scores first; player 2 hits more, so the lead changes
        tap leftSling; sleep 1.5
        for k in rightSling spinner leftInlane; do tap $k; sleep 1; done
        [ $r = 2 ] && [ $((b % 2)) = 0 ] && for k in spinner rightSling leftInlane; do tap $k; sleep 1; done
        sleep 4; bash "$T/ctl.sh" drain > /dev/null 2>&1
        for i in $(seq 20); do [ "$(balls)" -gt "$n" ] && break; over && break; sleep 1; done
        over && break
    done
    for i in $(seq 40); do over && break; sleep 1; done
    cp "$LOG" "$O/pad.log"
    over || { say "FAIL the game was not reported"; exit 3; }
    say "time $r: $(balls) balls, $(grep -ac '"post"' "$O/server.jsonl") posts; $(grep -a '"post"' "$O/server.jsonl" | grep -av '"event"' | grep -ao '"game_number": [0-9]*\|"scores": \[[^]]*\]' | tr '\n' ' ')"
    off > /dev/null 2>&1; SRV=; WP=; sleep 5
done
say PASS
