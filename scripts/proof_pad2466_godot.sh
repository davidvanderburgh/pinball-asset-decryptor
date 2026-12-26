#!/bin/bash
# proof_pad2466_godot.sh looney|labyrinth|dune|winchester <out dir> <feed port> - a high score on a Godot game's rig
# (one slot, hidden, muted), as root: a game is played to the high score table, CAB is entered with the flippers and
# Start, the app's side (proof_pad2466_server.py) sends a drawn photo for it, and the photo in attract is shown, taken
# off by a flipper, shown again and gone once it is removed. dune has no mode on the card, only the feed; the others one
# that scores millions. BoF needs BOF_KEYS in the environment. The game's own high scores are put back at the end.
set -u
TITLE=$1; O=$2; PORT=$3; WHO=PAD-2466
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
(exec 3<> /dev/tcp/127.0.0.1/$PORT) 2>/dev/null && { echo "port $PORT is in use by another run"; exit 1; }
rm -rf "$O"; mkdir -p "$O/src"
say() { echo "$(date +%H:%M:%S) $*"; }
case $TITLE in
    looney) MK=mkspkmodes; LABEL=legends_of_tera-2025.10.08; UPD="$IM/Spooky/2025.10.08.looney"; HIT=inlane_left ;;
    labyrinth) MK=mkbofmodes; LABEL=labyrinth-2026.01.30; UPD="$IM/BoF/lab.fun"; HIT=inlane_left ;;
    dune) MK=mkbofmodes; LABEL=dune-2026.11.10; UPD="$IM/BoF/dune.fun"; HIT=none ;;
    winchester) MK=mkbofmodes; LABEL=winchester-2026.04.29; UPD="$IM/BoF/winchester.fun"; HIT=${HIT:-inlane_left} ;;
esac
python3 - "$W" "$MK" "$LABEL" "$O" "$PORT" "$HIT" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import json, os, sys
root, maker, label, out, feed, hit = sys.argv[1:]
for p in (("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(root, *p))
mk = __import__(maker)
port, src, pad = mk.load_port(label), os.path.join(out, "src"), os.path.join(out, "pad")
bare = hit == "none"                             # the packer wants a mode: it is taken off the card again below
hit = next(k for k in port["switch_ids"] if "inlane" in k) if bare else hit
open(os.path.join(src, "title.cfg"), "w").write("game = %s\n" % port.get("game", label))
open(os.path.join(src, "1_big.mode"), "w").write("name = BIG\nstart = %s\nstart_count = 1\nshots = %s\n"
                                                 "points = 7000000\nseconds = 60\ncomplete = 0\n"
                                                 "complete_points = 0\n" % (hit, hit))
problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
mk.stage(src, pad, port)
os.makedirs(os.path.join(pad, "modes"), exist_ok=True)
for name in os.listdir(os.path.join(pad, "modes")):
    if bare and name.endswith(".mode"):
        os.remove(os.path.join(pad, "modes", name))
open(os.path.join(pad, "modes", "scorefeed.cfg"), "w").write("feed http://127.0.0.1:%s/scores\ntitle %s\n" % (feed, label))
json.dump(port["switch_ids"], open(os.path.join(out, "switches.json"), "w"))
PY
n() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$O/switches.json" "$1"; }
S=
for k in $(seq 360); do
    S=$(bash "$L" take --any "$WHO" "photos $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
if [ "$TITLE" = looney ]; then
    export SPK_PAD_OVERLAY=$O/pad; T=$W/tools/spooky_emu; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log
    HOMES=$SPK_ROOT/nv$S/looney/home
    tap() { python3 "$T/sw.py" "$1" pulse "${2:-150}" > /dev/null 2>&1; }
    COIN=$(n coin)
else
    export BOF_TITLE=$TITLE BOF_PAD_OVERLAY=$O/pad; T=$W/tools/bof_emu; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
    HOMES=$BOF_HOMES/$TITLE
    tap() { bash "$T/ctl.sh" tap "$1" "${2:-150}" > /dev/null 2>&1; }
    COIN=$(n coin_1)
fi
START=$(n start); TILT=$(n tilt); LEFT=$(n flipper_button_ll); RIGHT=$(n flipper_button_lr)
( while sleep 60; do bash "$L" use "$S" "$WHO" "photos $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=
off() {
    cp "$LOG" "$O/pad.log"; bash "$T/killgame.sh"; bash "$T/stop.sh"; sleep 2
    find "$HOMES" -name 'user_data*.cfg' -not -path '*pad2466*' -delete
    [ -d "$O/scores" ] && (cd "$O/scores" && cp -a --parents . "$HOMES/")
    kill $KEEP $SRV $WP; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1' EXIT
# the game's own high scores are set aside: it starts with its defaults
mkdir -p "$O/scores"; [ -d "$HOMES" ] && (cd "$HOMES" && find . -name 'user_data*.cfg' -exec cp -a --parents {} "$O/scores/" \; -delete)
shot() { bash "$T/shot.sh" "$O/$1.png" > /dev/null 2>&1; }
# what the picture itself shows, whatever the log says
seen() { python3 "$W/scripts/proof_pad2466_seen.py" "$O/$1.png" "$2"; }
shown() { grep -acE 'photos: [0-9a-f]+ is shown' "$LOG"; }
wl() { local i; for i in $(seq $(($2 * 4))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.25; done; return 1; }
next_shown() { local i; for i in $(seq $(($2 * 4))); do [ "$(shown)" -gt "$1" ] && return 0; sleep 0.25; done; return 1; }
nameless() { find "$HOMES" -name user_data.cfg -exec grep -qE '"?inits"?: *""' {} \; -print 2>/dev/null | grep -q .; }
no() { shot failed; say "FAIL $*"; grep -a "photos:" "$LOG" | tail -5; exit 3; }
# in {}: the script may change while it runs
{
python3 "$W/scripts/proof_pad2466_server.py" "$PORT" "$O" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
rm -f "$LOG"; say "rig $S, booting"
timeout 2400 bash "$T/watch.sh" "$UPD" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
wl 'PadModes joined' 600 || no "boot: $(tail -2 "$O/boot.out")"
wl 'photos: the app has 0' 90 || no "no list read"
say "$(grep -a 'photos:' "$LOG" | tail -1 | cut -c1-150)"; sleep 15
for k in $(seq 24); do tap "$COIN"; sleep 1.5; tap "$START" 200; sleep 6; grep -qa "ball_started" "$LOG" && break; done
shot play; say "started"
for b in $(seq 9); do
    B=$(grep -ac ball_started "$LOG")
    if [ "$TITLE" = looney ]; then python3 "$T/sw.py" plunge > /dev/null 2>&1; else tap "$(n launch)" 200; sleep 1; bash "$T/ctl.sh" plunge > /dev/null 2>&1; fi
    sleep 5
    if [ "$HIT" = none ]; then for i in sling_left pop_bumper spinner_left target1 target2 target3 inlane_left; do tap "$(n $i)"; sleep 0.5; done; fi
    if [ "$HIT" != none ]; then for i in 1 2 3; do tap "$(n $HIT)"; sleep 1; done; [ "$b" = 1 ] && shot scoring; fi
    if [ "$TITLE" = looney ]; then
        for k in 12 20 28 12 20 18 12; do tap $k; sleep 1; done; sleep 12; python3 "$T/sw.py" drain > /dev/null 2>&1
    else for i in 1 2 3; do tap "$TILT" 200; sleep 4.5; done; sleep 3; bash "$T/ctl.sh" drain > /dev/null 2>&1; fi
    for i in $(seq 60); do nameless && break; [ "$(grep -ac ball_started "$LOG")" -gt "$B" ] && break; sleep 1; done
    nameless && break
    grep -qa "score feed: game 1 posted" "$LOG" && no "the game ended with no high score"
done
nameless || no "no high score after $b balls"
say "a high score with no name yet, after $b balls"; sleep 6; shot entry
grep -q '"high_score"' "$O/server.jsonl" && no "told before the name was entered"
press() { local i; for i in $(seq "$2"); do tap "$1" 90; sleep 1.2; done; }
press "$RIGHT" 2; press "$START" 1; press "$LEFT" 2; press "$START" 1; press "$RIGHT" 1; press "$START" 1
shot letters; press "$LEFT" 2; press "$START" 1
for i in $(seq 40); do grep -q '"event": "high_score"' "$O/server.jsonl" && break; sleep 0.5; done
shot entered; grep '"event": "high_score"' "$O/server.jsonl" | cut -c1-300 | grep . || no "no high_score post"
next_shown 0 150 || no "the photo never came up"
for i in 1 2 3 4 5 6 7 8; do shot "film_$i"; done
say "$(grep -a 'photos:' "$LOG" | tail -1 | cut -c1-120)"
k=$(shown); next_shown "$k" 60 || no "it did not come back"; sleep 1; shot photo; tap "$LEFT"; sleep 0.4; shot flipper
seen photo yes || no "the log says the photo is shown, the screen does not show it"
seen flipper no || { sleep 1; shot flipper; seen flipper no; } || no "the flipper did not take the photo off"
t0=$(date +%s); k=$(shown); next_shown "$k" 90 || no "it did not come back after the flipper"
say "back $(($(date +%s) - t0)) s after the flipper"; sleep 1; touch "$O/remove"
wl 'photos: .* was removed' 40 || no "the removed photo stayed"
shot removed; seen removed no || no "the removed photo is still on the screen"; k=$(shown); next_shown "$k" 60 && no "a removed photo was shown"
kill $SRV; wl 'photos: none now' 40 || no "the app went and nothing was said"; sleep 35
say "lines after the app went: $(grep -a 'photos:' "$LOG" | sed -n '/none now/,$p' | wc -l)"
grep -a "photos:" "$LOG" | cut -c1-140 | tail -12
grep -aciE "SCRIPT ERROR|Parse Error" "$LOG" "$O/boot.out"
say "PASS $TITLE"
exit 0
}
