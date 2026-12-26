#!/bin/bash
# proof_pad2466_unity.sh h78|um|bj|scooby|tcm|ed <out dir> <feed port> [seed] - a high score on a Spooky Unity game's rig
# (one slot, hidden, muted), as root: a game is played to the high score table, CAB is entered with the flippers and a
# button, the app's side (proof_pad2466_server.py) sends a drawn photo for it, and the photo in attract is shown, taken
# off by a flipper, shown again and gone once it is removed. A mode that scores millions is on the card. seed: no game is
# played, a photo is there from the start (drawing only). The rig's own saved scores are put back at the end.
set -u
TITLE=$1; O=$2; PORT=$3; SEED=${4:-}; WHO=PAD-2466
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; T=$W/tools/spooky_emu
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Spooky"
rm -rf "$O"; mkdir -p "$O/src"
say() { echo "$(date +%H:%M:%S) $*"; }
PICK=87                                     # the button that takes a letter
case $TITLE in                              # HIT starts the mode; HITS: the ball hit something, no free ball back
    h78) LABEL=halloween_78-1.18.1; UPD=$IM/code_H78.pkg; HIT=slingr; HITS="37 51 7 37 51 12 37" ;;
    um) LABEL=ultraman-1.18; UPD=$IM/code_UM.pkg; HIT=slingr; HITS="37 51 7 37 51 12 37" ;;
    bj) LABEL=beetlejuice-2026.09.15.11; UPD=${UPD:-$IM/v2026.09.15.11.beetlejuice}; HIT=left_sling; HITS="20 12 25 28 20 12 14 26" ;;
    scooby) LABEL=scooby_doo-2025.12.01.09; UPD=$IM/v2025.12.01.09.scooby; HIT=left_sling; HITS="14 22 32 33 14 22 20" ;;
    tcm) LABEL=texas_chainsaw-1.00; UPD=$IM/tcm-1_00.pkg; HIT=sling_left_switch; HITS="20 12 18 20 12 14 8"; PICK=85 ;;
    ed) LABEL=evil_dead-2026.07.15; UPD=$IM/2026.07.15.ed; HIT=left_sling; HITS="51 58 61 63 51 22 53"; PICK=85 ;;
esac
python3 - "$W" "$LABEL" "$O" "$PORT" "$HIT" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import json, os, sys
root, label, out, feed, hit = sys.argv[1:]
for p in (("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(root, *p))
import mkspkmodes as mk
port, src, pad = mk.load_port(label), os.path.join(out, "src"), os.path.join(out, "pad")
open(os.path.join(src, "title.cfg"), "w").write("game = %s\n" % port["game"])
open(os.path.join(src, "1_big.mode"), "w").write("name = BIG\nstart = %s\nstart_count = 1\npoints = 7000000\nshots = %s\n"
                                                 "seconds = 60\ncomplete = 0\ncomplete_points = 0\n" % (hit, hit))
problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
mk.stage(src, pad, port)
open(os.path.join(pad, "modes", "scorefeed.cfg"), "w").write(
    "feed http://127.0.0.1:%s/scores\ntitle %s\n" % (feed, port["title"]))
json.dump({"hit": port["switch_ids"][hit] if isinstance(port["switch_ids"], dict)
           else port["switch_ids"][port["switches"].index(hit)], "title": port["title"]}, open(os.path.join(out, "port.json"), "w"))
PY
j() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$O/port.json" "$1"; }
S=
for k in $(seq 360); do
    bash "$L" free > /dev/null 2>&1 || { sleep 5; continue; }       # never a slot this ticket's other run is in
    S=$(bash "$L" take --any "$WHO" "photos $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$O/pad
. "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log; NV=$SPK_ROOT/nv$S/$TITLE
( while sleep 60; do bash "$L" use "$S" "$WHO" "photos $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=
off() {
    cp "$LOG" "$O/pad.log"; bash "$T/killgame.sh"; bash "$T/stop.sh"; sleep 2
    cp -a "$NV" "$O/nv_after"
    if [ -d "$O/nv_before" ]; then rsync -a --delete "$O/nv_before/" "$NV/"; else rm -rf "${NV:?}"; fi
    kill $KEEP $SRV $WP; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1' EXIT
[ -d "$NV" ] && cp -a "$NV" "$O/nv_before"
sw() { python3 "$T/sw.py" "$@" > /dev/null 2>&1; }
tap() { sw "$1" pulse "${2:-150}"; }
press() { local i; for i in $(seq "$2"); do tap "$1" 80; sleep 0.7; done; }
shot() { bash "$T/shot.sh" "$O/$1.png" > /dev/null 2>&1; }
# what the picture itself shows, whatever the log says
seen() { python3 "$W/scripts/proof_pad2466_seen.py" "$O/$1.png" "$2"; }
shown() { grep -acE 'photos: [0-9a-f]+ is shown' "$LOG"; }
wl() { local i; for i in $(seq $(($2 * 4))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.25; done; return 1; }
next_shown() { local i; for i in $(seq $(($2 * 4))); do [ "$(shown)" -gt "$1" ] && return 0; sleep 0.25; done; return 1; }
no() { shot failed; say "FAIL $*"; grep -a "photos:" "$LOG" | cut -c1-200 | tail -5; exit 3; }
balls() { local c; c=$(grep -ac "ball_start (" "$LOG"); echo "${c:-0}"; }
told() { grep -q '"event": "high_score"' "$O/server.jsonl"; }
R=$(python3 -c "import sys; sys.path.insert(0, '$T'); import spktitles as s; a=s.aliases('$TITLE'); print(a['lflip'], a['rflip'])")
LEFT=${R% *}; RIGHT=${R#* }
letters() {                                 # CAB, and the entry's end
    press "$RIGHT" 2; press "$PICK" 1; press "$LEFT" 2; press "$PICK" 1; shot letters; press "$RIGHT" 1; press "$PICK" 1
    case $TITLE in
        bj) sw "$LEFT" on; sleep 0.3; sw "$RIGHT" on; sleep 0.3; sw "$LEFT" off; sw "$RIGHT" off; sleep 0.7; press "$PICK" 1 ;;
        h78|um) press "$PICK" 1 ;;
        tcm|ed) press "$LEFT" "${END:-2}"; shot end; press "$PICK" 1 ;;
    esac
}
# in {}: the script may change while it runs
{
python3 "$W/scripts/proof_pad2466_server.py" "$PORT" "$O" ${SEED:+--seed "$(j title)" CAB 12345678} > "$O/server.out" 2>&1 < /dev/null & SRV=$!
sleep 3; kill -0 $SRV 2>/dev/null && [ -s "$O/server.out" ] || { say "FAIL no server: $(tail -1 "$O/server.out")"; exit 3; }
rm -f "$LOG"; say "rig $S, booting"
timeout 3000 bash "$T/watch.sh" "$UPD" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
wl 'PadRuntime added' 900 || no "boot: $(tail -2 "$O/boot.out")"
wl 'photos: the app has' 120 || no "no list read"
say "$(grep -a 'photos:' "$LOG" | head -1 | cut -c1-240)"; sleep 20
if [ -z "$SEED" ]; then
for k in $(seq 24); do sw coin; sleep 1.5; sw start; sleep 8; [ "$TITLE" = scooby ] && { sw launch; sleep 6; }; [ "$(balls)" -gt 0 ] && break; done
shot play; [ "$(balls)" -gt 0 ] || no "no game started"; say "started after $k"
for b in $(seq 12); do
    n=$(balls); sw plunge; sleep 5; for i in 1 2 3; do tap "$(j hit)"; sleep 1; done
    for k in $HITS; do tap "$k" 200; sleep 1; done; [ "$b" = 1 ] && shot scoring; say "ball $n, plunge $b"
    if [ "$TITLE" = bj ]; then for i in 1 2 3 4; do tap 84 200; sleep 2.5; done; sleep 2     # its ball save is long: tilted away
    else sleep "${SAVE:-12}"; fi
    sw drain; [ "$TITLE" = bj ] && { sleep 3; sw drain; }
    for i in $(seq 25); do [ "$(balls)" -gt "$n" ] && break; sleep 1; done
    [ "$(balls)" -gt "$n" ] || { [ "$n" -ge 3 ] && break; }
done
say "$(balls) balls in $b plunges"; sleep "${ENTRY:-3}"; shot entry; told && no "told before the name was entered"
letters; sleep 2; shot entered
for i in $(seq 60); do told && break; sleep 0.5; done
grep '"event": "high_score"' "$O/server.jsonl" | cut -c1-300 | grep . || no "no high_score post"
fi
next_shown 0 200 || no "the photo never came up"
for i in 1 2 3 4 5 6; do shot "film_$i"; done
k=$(shown); next_shown "$k" 90 || no "it did not come back"; sleep 1; shot photo; tap "$LEFT"; sleep 0.8; shot flipper
seen photo yes || no "the log says the photo is shown, the screen does not show it"
seen flipper no || { sleep 1; shot flipper; seen flipper no; } || no "the flipper did not take the photo off"
t0=$(date +%s); k=$(shown); next_shown "$k" 90 || no "it did not come back after the flipper"
say "back $(($(date +%s) - t0)) s after the flipper"
# a flipper 17 s before one of the game's 15 s looks at the list: the photo comes 2 s before that look, and is removed then
python3 - "$O/server.jsonl" <<'PY'
import json, sys, time
t0 = time.time()
look = [json.loads(x)["t"] for x in open(sys.argv[1]) if '"list"' in x][-1]
p = t0 + 32
time.sleep(p + (look - 2 - p) % 15 - time.time())
PY
k=$(shown); tap "$LEFT"; next_shown "$k" 40 || no "it did not come back 15 s after a press"; touch "$O/remove"
wl 'photos: .* was removed' 40 || no "the removed photo stayed"
sleep 1; shot removed; seen removed no || no "the removed photo is still on the screen"; k=$(shown); next_shown "$k" 60 && no "a removed photo was shown"
kill $SRV; sleep 50
grep -a "photos:" "$LOG" | cut -c1-170 | tail -14
say "exceptions $(grep -ac Exception "$LOG")"
say "PASS $TITLE $SEED"
exit 0
}
