#!/bin/bash
# proof_pad2580_proc.sh ap|dp|rm|ac <out dir> <feed port> [off] - chat's vote on a P-ROC game's rig (one slot, hidden,
# muted), as root in PAD-Runtime. The app's side is scripts/proof_pad2555_server.py: the real votes and the real chat
# reader, with a stand-in for Twitch's server. A game is started, then votes are won by a mode of ours and by each thing
# this game offers; the ball ends while the lights are out; the app is closed in the middle of a vote and the game plays
# on; the app comes back and the game is played to its end. off: votes are off in the app (the picture before).
# <out dir>/film.mkv is the screen, server.jsonl the app's side, pad.log the game's own log with the lines of
# proof_pad2580_probe.py (what the game has), which goes on a copy of the runtime. DP takes a build that prepare.py made, by name, in
# DP_BUILD.
set -u
TITLE=$1; O=$2; PORT=$3; OFF=${4:-}; WHO=PAD-2580
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
rm -rf "$O"; mkdir -p "$O/src" "$O/copy"
say() { echo "$(date +%H:%M:%S) $*"; }
cp -r "$W/tools" "$O/copy/tools"; ln -s "$W/pinball_decryptor" "$O/copy/pinball_decryptor"
sed 's/\r$//' "$W/scripts/proof_pad2580_probe.py" >> "$O/copy/tools/spooky_emu/modes/proc/padmodes_proc.py"
[ "$TITLE" = dp ] && DARK=0 || DARK=255
echo "PROBE_BLACK = $DARK" >> "$O/copy/tools/spooky_emu/modes/proc/padmodes_proc.py"
C=$O/copy/tools; KIND=$TITLE; PLUNGE=
case $TITLE in
    rm) LABEL=rick_and_morty-2022.09.02; HIT=spinner; HITS="slingRight leftInlane"; UPD=$IM/Spooky/rm-gamecode-20220902.pkg ;;
    ac) KIND=rm; LABEL=alice_cooper-1.1.0.5; HIT=spinner; HITS="slingr slingl"; UPD=$IM/Spooky/ac-gamecode.pkg ;;
    ap) LABEL=houdini-21.10.25; HIT=leftSling; HITS="rightSling spinner"; UPD=$IM/AP/houdini-gamecode_21.10.25.pkg ;;
    dp) LABEL=big_lebowski-1.15; HIT=leftSling; HITS="rightSling spinner" ;;
esac
python3 - "$O/copy" "$LABEL" "$O" "$PORT" "$HIT" $KIND "$HITS" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import json, os, sys
root, label, out, feed, hit, kind, hits = sys.argv[1:]
for p in (("tools", "proc_modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(root, *p))
mk = __import__("mkspkmodes" if kind == "rm" else "mkprocmodes")
port, src, pad = mk.load_port(label), os.path.join(out, "src"), os.path.join(out, "pad")


def put(name, text):
    with open(os.path.join(src, name), "w", newline="\n") as f:
        f.write(text)


put("title.cfg", "game = %s\n" % port.get("game", label))
MODE = "name = %s\nstart = %s\nstart_count = 99\nshots = %s\npoints = 50000\nseconds = 15\ncomplete = 0\ncomplete_points = 0\n"
put("1_a.mode", MODE % ("MIDNIGHT RUN", hit, hits))
put("2_b.mode", MODE % ("DOUBLE TROUBLE", hit, hits))
problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
if kind != "dp":                # DP: run_game.sh takes the modes folder and lays the runtime beside it
    mk.stage(src, pad, port)
with open(os.path.join(src if kind == "dp" else os.path.join(pad, "modes"), "scorefeed.cfg"), "w") as f:
    f.write("feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (feed, port["title"]))
E = {"award points": "10% MORE POINTS", "award save": "15 SECOND BALL SAVE", "award ball": "ADD A BALL", "award extra": "EXTRA BALL",
     "handicap points": "LOSE 10% OF THE SCORE", "handicap flippers": "CROSSED FLIPPERS", "handicap lights": "LIGHTS OUT"}
rounds = [{"on": ["MIDNIGHT RUN", "award save", "handicap lights"], "for": "MIDNIGHT RUN", "votes": 7, "against": 3, "seconds": 14}]
for act in ("award points", "handicap points", "award save", "award extra", "handicap flippers", "handicap lights", "handicap lights",
            "award ball"):
    rounds.append({"on": [act, "DOUBLE TROUBLE"], "for": E[act], "votes": 5, "against": 2, "seconds": 10})
rounds.append({"on": ["DOUBLE TROUBLE", "award points", "handicap points"], "votes": 5, "against": 2, "seconds": 60})
json.dump(rounds, open(os.path.join(out, "rounds.json"), "w"))
json.dump([{"on": ["DOUBLE TROUBLE", "award points"], "votes": 0, "seconds": 10}], open(os.path.join(out, "rounds2.json"), "w"))
PY
S=
for k in $(seq 360); do
    S=$(bash "$L" take --any "$WHO" "votes $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$O/pad PADMODES_DIR=$O/pad
NSF=
case $KIND in
    rm) T=$C/spooky_emu; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; NSF=$SPP_RIG/ns.pid; SHOT=$T/proc/shot.sh; RIG=$SPP_RIG
        if [ "$TITLE" = rm ]; then D=RickAndMorty; else D=code; fi
        LOG=$SPP_RIG/game/$D/pad/padmodes.log ;;
    ap) T=$C/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log; SHOT=$T/shot.sh; RIG=$AP_RIG ;;
    dp) T=$C/dp_emu; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log; SHOT=$T/shot.sh; RIG=$DP_RIG; export PADMODES_DIR=$O/src ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "votes $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=; FP=
off() {
    [ -n "$FP" ] && { kill -INT $FP; sleep 2; }
    cp "$LOG" "$O/pad.log"; cp "$RIG"/game.out "$RIG"/rig.log "$O/"
    bash "$T/killgame.sh"; [ $KIND = rm ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"
    kill $KEEP $SRV $WP; bash "$L" release "$S" "$WHO"; rm -rf "$O/copy"
}
trap 'off > /dev/null 2>&1; pkill -f "proof_pad2555_server.py $PORT "' EXIT
tap() {
    if [ $KIND = rm ]; then bash "$T/proc/sw.sh" tap "$1" "${2:-150}"; else (cd "$T" && python3 sw.py "$1" tap "${2:-150}"); fi > /dev/null 2>&1
}
sw() {                                      # coin|plunge|drain
    case $KIND-$1 in
        dp-coin) tap credit1 ;;
        *-coin) tap coin1; [ $KIND = ap ] && { sleep 0.5; tap coin1; } ;;
        rm-plunge) if [ "$TITLE" = rm ]; then tap launchBall 200; else tap launchBallButton 200; fi ;;
        rm-drain) bash "$T/proc/sw.sh" drain ;;
        ap-*) bash "$T/ctl.sh" "$1" ;;
        dp-plunge) tap launchButton 200; sleep 1; tap shooterLaneExit ;;
        dp-drain) for k in 1 2 3 4 5 6; do tap trough$k 120; done ;;
    esac > /dev/null 2>&1
}
shot() { bash "$SHOT" "$O/$1.png" > /dev/null 2>&1; }
n() { local c; c=$(grep -acE "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
# until <regex> <how many> <secs>: the game's log has it that often
until_() { local i; for i in $(seq $(($3 * 5))); do [ "$(n "$1")" -ge "$2" ] && return 0; sleep 0.2; done; return 1; }
serve() { ${NSF:+nsenter -t "$(cat "$NSF")" -n} python3 "$W/scripts/proof_pad2555_server.py" "$PORT" "$O" "$1"; }
up() { serve "$O/$1" >> "$O/server.out" 2>&1 < /dev/null & SRV=$!; }
film() {
    local d s; d=$(cat "$RIG/display"); s=$(ffprobe -v error -show_entries stream=width,height -of csv=s=x:p=0 "$O/play.png")
    ${NSF:+nsenter -t "$(cat "$NSF")" -n} ffmpeg -loglevel error -y -f x11grab -framerate 25 -video_size "$s" -i "$d+0,0" -t 1500 \
        -c:v libx264 -preset ultrafast -crf 20 "$O/film.mkv" < /dev/null > "$O/film.out" 2>&1 &
    FP=$!; date +%s.%N > "$O/film.t0"
}
hits() { local h; for h in $HIT $HITS; do tap "$h"; sleep 0.4; done; }
{
[ -n "$OFF" ] && touch "$O/chat_off"
rm -f "$LOG"; [ -n "$NSF" ] && rm -f "$NSF"
[ -z "$NSF" ] && up rounds.json
say "rig $S, booting"
if [ $KIND = dp ]; then set -- "$T/run_game.sh" "$DP_BUILD"; else set -- "$T/watch.sh" "$UPD"; fi
timeout 3000 bash "$@" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
until_ 'PadModes joined|PadRuntime added|joined the game' 1 900 || { say "boot failed: $(tail -3 "$O/boot.out")"; exit 3; }
[ -n "$NSF" ] && up rounds.json
say "$(grep -a 'chat: ready' "$LOG")"; sleep 20; shot attract
for k in $(seq 24); do sw coin; sleep 1.5; tap startButton 200; sleep 8; [ "$(n 'ball starting')" -gt 0 ] && break; done
shot play; film; say "game after $k Start(s): $(n 'ball starting')"
sw plunge; sleep 4; hits
if [ -n "$OFF" ]; then sleep "${WAIT:-12}"; shot before; hits; exit 0; fi
until_ 'chat: vote [0-9]+ is open' 1 60 || { shot failed; say "no vote"; tail -5 "$LOG"; exit 3; }
sleep 9; shot vote; until_ 'chat: vote [0-9]+ - ' 1 20; sleep 1; shot won
until_ "chat: the vote's mode started" 1 30 && { say "the mode started"; sleep 2; shot mode; hits; hits; }
for r in $(seq 8); do
    before=$(n 'chat: .* (done|not done)')
    for i in $(seq 100); do [ "$(n 'chat: .* (done|not done)')" -gt "$before" ] && break; [ $((i % 6)) = 1 ] && hits; sleep 1; done
    a=$(grep -aE 'chat: .* (done|not done)' "$LOG" | tail -1); say "$a"
    sleep 1; shot "did$r"
    # the second time, the ball ends while the lights are out
    [ "$r" = 7 ] && { say "drain"; for d in 1 2 3; do sw drain; until_ "lights are the game's again .*(ball|game)" 1 5 && break; done
                      sleep 9; sw plunge; sleep 3; hits; }
done
sleep 3
v=$(n 'chat: vote [0-9]+ is open'); until_ 'chat: vote [0-9]+ is open' "$((${v:-0} + ${NEXT:-1}))" 20
sleep 7; shot lastvote; kill $SRV; pkill -f "proof_pad2555_server.py $PORT " ; say "the app is closed in the middle of a vote"
until_ 'the app is not there' 1 60; sleep 2; shot closed; hits; sleep 1; hits; say "played on: $(grep -a 'PROBE score' "$LOG" | tail -1)"
up rounds2.json; sleep 3; hits; sleep 6; until_ 'the app has votes on' 2 30 && say "votes are on again"
for b in $(seq 40); do
    grep -qa '"over": 1' "$O/server.jsonl" && break
    sw drain; sleep 6; sw plunge; sleep 5
done
say "after $b drains: $(grep -ac '"over": 1' "$O/server.jsonl") over post(s)"; sleep 5; shot end
grep -aE "chat:" "$LOG" | cut -c1-200
exit 0
}
