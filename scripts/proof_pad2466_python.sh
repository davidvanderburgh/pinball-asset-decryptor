#!/bin/bash
# proof_pad2466_python.sh rm|ac|ap|bbq|dp <out dir> <feed port> [seed] - a high score on a P-ROC game's rig (one slot,
# hidden, muted), as root: a game is played to the high score table, initials are entered with the flippers and a button,
# the app's side (proof_pad2466_server.py) sends a drawn photo for it, and the photo in attract is shown, taken off by a
# flipper, shown again and gone once it is removed. A mode that scores millions is on the card. seed: no game is played, a
# photo is there from the start (drawing only). DP takes its disk image in DP_IMG. Each rig starts with the build's own
# saved scores and is thrown away. HOLD=1 stops at the initials until <out dir>/go is there.
set -u
TITLE=$1; O=$2; PORT=$3; SEED=${4:-}; WHO=PAD-2466
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
rm -rf "$O"; mkdir -p "$O/src"
say() { echo "$(date +%H:%M:%S) $*"; }
KIND=ap; LEFT=flipperLwL; RIGHT=flipperLwR; PICK=startButton    # HIT starts the mode; HITS: what the ball hits after
case $TITLE in
    rm) KIND=rm; LABEL=rick_and_morty-2022.09.02; HIT=spinner; HITS="slingRight house leftInlane" ;;
    ac) KIND=rm; LABEL=alice_cooper-1.1.0.5; HIT=spinner; HITS="slingr slingl inlaneLeft"; PICK=launchBallButton ;;
    ap) LABEL=houdini-21.10.25; HIT=leftSling; HITS="rightSling spinner leftInlane"; UPD=$IM/AP/houdini-gamecode_21.10.25.pkg ;;
    bbq) LABEL=bbq-24.07.04; HIT=leftSling; HITS="rightSling leftSpinner leftInlane"; UPD=$IM/AP/bbq-gamecode_24.07.04.pkg ;;
    dp) KIND=dp; LABEL=big_lebowski-1.15; HIT=leftSling; HITS="rightSling spinner leftInlane"; UPD="$IM/Dutch Pinball/TBL-v1.15.zip" ;;
esac
python3 - "$W" "$LABEL" "$O" "$PORT" "$HIT" $KIND "$HITS" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import os, sys
root, label, out, feed, hit, kind, hits = sys.argv[1:]
for p in (("tools", "proc_modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(root, *p))
import mkprocmodes as mk
if kind == "rm":
    import mkspkmodes as mk
port, src, pad = mk.load_port(label), os.path.join(out, "src"), os.path.join(out, "pad")
open(os.path.join(src, "title.cfg"), "w").write("game = %s\n" % port.get("game", label))
open(os.path.join(src, "1_big.mode"), "w").write("name = BIG\nstart = %s\nshots = %s\npoints = 7000000\n"
                                                 "seconds = 60\ncomplete = 0\ncomplete_points = 0\n" % (hit, hits))
problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
if kind != "dp":                # DP: run_game.sh takes the modes folder and lays the runtime beside it
    mk.stage(src, pad, port)
open(os.path.join(src if kind == "dp" else os.path.join(pad, "modes"), "scorefeed.cfg"), "w").write(
    "feed http://127.0.0.1:%s/scores\ntitle %s\n" % (feed, port["title"]))
open(os.path.join(out, "title.txt"), "w").write(port["title"])
PY
S=
for k in $(seq 360); do
    bash "$L" free > /dev/null 2>&1 || { sleep 5; continue; }       # never a slot this ticket's other run is in
    S=$(bash "$L" take --any "$WHO" "photos $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$O/pad PADMODES_DIR=$O/pad
NSF=
case $KIND in
    rm) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; NSF=$SPP_RIG/ns.pid; SHOT=$T/proc/shot.sh
        if [ $TITLE = rm ]; then UPD=$IM/Spooky/rm-gamecode-20220902.pkg; D=RickAndMorty; else UPD=$IM/Spooky/ac-gamecode.pkg; D=code; fi
        LOG=$SPP_RIG/game/$D/pad/padmodes.log ;;
    ap) T=$W/tools/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log; SHOT=$T/shot.sh ;;
    dp) T=$W/tools/dp_emu; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log; SHOT=$T/shot.sh; export PADMODES_DIR=$O/src ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "photos $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=
off() {
    cp "$LOG" "$O/pad.log"
    bash "$T/killgame.sh"; [ $KIND = rm ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"
    kill $KEEP $SRV $WP; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1' EXIT
tap() {
    if [ $KIND = rm ]; then bash "$T/proc/sw.sh" tap "$1" "${2:-150}"; else (cd "$T" && python3 sw.py "$1" tap "${2:-150}"); fi > /dev/null 2>&1
}
sw() {                                      # coin|plunge|drain
    case $KIND-$1 in
        dp-coin) tap credit1 ;;
        *-coin) tap coin1; [ $KIND = ap ] && { sleep 0.5; tap coin1; } ;;
        rm-plunge) if [ $TITLE = rm ]; then tap launchBall 200; else tap launchBallButton 200; fi ;;
        rm-drain) bash "$T/proc/sw.sh" drain ;;
        ap-*) bash "$T/ctl.sh" "$1" ;;
        dp-plunge) tap launchButton 200; sleep 1; tap shooterLaneExit ;;
        dp-drain) for k in 1 2 3 4 5 6; do tap trough$k 120; done ;;
    esac > /dev/null 2>&1
}
press() { local i; for i in $(seq "$2"); do tap "$1" 90; sleep "${GAP:-0.7}"; done; }
shot() { bash "$SHOT" "$O/$1.png" > /dev/null 2>&1; }
# what the picture itself shows, whatever the log says
seen() { python3 "$W/scripts/proof_pad2466_seen.py" "$O/$1.png" "$2"; }
shown() { grep -acE 'photos: [0-9a-f]+ is shown' "$LOG"; }
wl() { local i; for i in $(seq $(($2 * 4))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.25; done; return 1; }
next_shown() { local i; for i in $(seq $(($2 * 4))); do [ "$(shown)" -gt "$1" ] && return 0; sleep 0.25; done; return 1; }
no() { shot failed; say "FAIL $*"; grep -a "photos:" "$LOG" | cut -c1-200 | tail -5; exit 3; }
told() { grep -q '"event": "high_score"' "$O/server.jsonl"; }
balls() { local c; c=$(grep -ac "ball starting (ball" "$LOG"); echo "${c:-0}"; }
over() { grep -qa "score feed: game 1 posted" "$LOG"; }
letters() {                                 # C A B, and the entry's end
    case $TITLE in                          # rm: the keys move slowly, and END is one left of A
        rm) GAP=1.6; press $RIGHT 2; press $PICK 1; press $LEFT 2; press $PICK 1; press $RIGHT 1; press $PICK 1; shot letters
            press $LEFT 2; press $PICK 1 ;;
        dp) press $RIGHT 2; press $PICK 1; sleep 1          # save the score, a new profile; after the name: no full profile
            press $RIGHT 2; press $PICK 1; press $LEFT 2; press $PICK 1; press $RIGHT 1; press $PICK 1; shot letters
            press $PICK 1; sleep 3; press $LEFT 1 ;;
        *) press $RIGHT 2; press $PICK 1; press $LEFT 2; press $PICK 1; press $RIGHT 1; shot letters; press $PICK 1; sleep 1; press $PICK 1 ;;
    esac
}
serve() { ${NSF:+nsenter -t "$(cat "$NSF")" -n} python3 "$W/scripts/proof_pad2466_server.py" "$PORT" "$O" \
    ${SEED:+--seed "$(cat "$O/title.txt")" CAB 12345678}; }
# in {}: the script may change while it runs
{
rm -f "$LOG"; [ -n "$NSF" ] && rm -f "$NSF"
[ -z "$NSF" ] && { serve > "$O/server.out" 2>&1 < /dev/null & SRV=$!; }
say "rig $S, booting"
if [ $KIND = dp ]; then set -- "$DP_IMG" "$UPD"; else set -- "$UPD"; fi
timeout 3000 bash "$T/watch.sh" "$@" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
wl 'PadModes joined' 900 || no "boot: $(tail -2 "$O/boot.out")"
[ -n "$NSF" ] && { serve > "$O/server.out" 2>&1 < /dev/null & SRV=$!; }
wl 'photos: the app has' 120 || no "no list read"
say "$(grep -a 'photos:' "$LOG" | head -1 | cut -c1-240)"; sleep 15; shot attract
if [ -z "$SEED" ]; then
for k in $(seq 24); do sw coin; sleep 1.5; tap startButton 200; sleep 8; [ "$(balls)" -gt 0 ] && break; done
shot play; [ "$(balls)" -gt 0 ] || no "no game started"; say "started after $k"
for b in $(seq 20); do
    n=$(balls); sw plunge; sleep 5; tap "$HIT"; sleep 1.5
    for k in $HITS; do tap "$k"; sleep 1; done; [ "$b" = 1 ] && shot scoring
    sleep "${SAVE:-4}"; sw drain
    for i in $(seq 20); do [ "$(balls)" -gt "$n" ] && break; over && break; sleep 1; done
    over && break
done
say "$(balls) balls in $b plunges"; sleep "${ENTRY:-8}"; shot entry; told && no "told before the name was entered"
if [ -n "${HOLD:-}" ]; then for k in $(seq 1500); do [ -e "$O/go" ] && break; sleep 1; done; else letters; fi
sleep 2; shot entered
for i in $(seq 90); do told && break; sleep 0.5; done
grep '"event": "high_score"' "$O/server.jsonl" | cut -c1-300 | grep . || no "no high_score post"
fi
next_shown 0 200 || no "the photo never came up"
for i in 1 2 3 4 5 6; do shot "film_$i"; done
k=$(shown); next_shown "$k" 90 || no "it did not come back"; sleep 1; shot photo; tap $LEFT; sleep 0.6; shot flipper
seen photo yes || no "the log says the photo is shown, the screen does not show it"
seen flipper no || { sleep 1; shot flipper; seen flipper no; } || no "the flipper did not take the photo off"
t0=$(date +%s); k=$(shown); next_shown "$k" 90 || no "it did not come back after the flipper"
say "back $(($(date +%s) - t0)) s after the flipper"; sleep 1; touch "$O/remove"
wl 'photos: .* was removed' 40 || no "the removed photo stayed"
sleep 1; shot removed; seen removed no || no "the removed photo is still on the screen"; k=$(shown); next_shown "$k" 60 && no "a removed photo was shown"
kill $SRV; sleep 50
grep -a "photos:" "$LOG" | cut -c1-170 | tail -14
say "tracebacks $(grep -ac Traceback "$LOG")"
say "PASS $TITLE $SEED"
exit 0
}
