#!/bin/bash
# proof_pad2580_godot.sh looney|labyrinth|dune|winchester|bonjovi <out dir> <feed port> [short|end] - chat's vote on a Godot
# game's rig (one slot, hidden, muted), as root in PAD-Runtime. The app's side is scripts/proof_pad2555_server.py: the real
# phone page, the real votes, a stand-in for Twitch's chat on this PC. A game is played; one vote after another is won by a
# mode of ours and by each thing this game offers; the ball ends while the lights are out; at last the app is closed in the
# middle of a vote and the game plays on. short: a mode and the points only. BoF needs BOF_KEYS in the environment
# (scripts/proof_pad2580_godot_run.py). end: a mode, the extra ball, and
# the ball lost while the lights are out. <out dir>/film.mkv is the whole game, server.jsonl the app's side, pad.log the game's.
set -u
TITLE=$1; O=$2; PORT=$3; SHORT=${4:-}; WHO=PAD-2580
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
(exec 3<> /dev/tcp/127.0.0.1/$PORT) 2>/dev/null && { echo "port $PORT is in use by another run"; exit 1; }
rm -rf "$O"; mkdir -p "$O/src"
say() { echo "$(date +%H:%M:%S) $*"; }
MK=mkbofmodes; HIT=inlane_left
case $TITLE in
    looney) MK=mkspkmodes; LABEL=legends_of_tera-2025.10.08; UPD="$IM/Spooky/2025.10.08.looney" ;;
    labyrinth) LABEL=labyrinth-2026.01.30; UPD="$IM/BoF/lab.fun" ;;
    dune) LABEL=dune-2026.11.10; UPD="$IM/BoF/dune.fun"; HIT= ;;
    winchester) LABEL=winchester-2026.04.29; UPD="$IM/BoF/winchester.fun" ;;
    bonjovi) LABEL=bonjovi-2026.10.01; UPD="$IM/BoF/bon-jovi_2026.10.01.fun"; HIT= ;;
esac
python3 - "$W" "$MK" "$LABEL" "$O" "$PORT" "$HIT" "$SHORT" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import json, os, sys
root, maker, label, out, feed, hit, short = sys.argv[1:]
for p in (("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(root, *p))
mk = __import__(maker)
port, src, pad = mk.load_port(label), os.path.join(out, "src"), os.path.join(out, "pad")
hit = hit or next(k for k in port["switch_ids"] if "inlane" in k)
def put(name, text):
    with open(os.path.join(src, name), "w", newline="\n") as f:
        f.write(text)
put("title.cfg", "game = %s\n" % port.get("game", label))
MODE = "name = %s\nstart = %s\nstart_count = 90\nshots = %s\npoints = 50000\nseconds = %d\ncomplete = 0\ncomplete_points = 0\n"
put("1_rush.mode", MODE % ("GOLD RUSH", hit, hit, 14))
put("2_night.mode", MODE % ("LAST STAND", hit, hit, 14))
put("scorefeed.cfg", "feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (feed, label))
problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
mk.stage(src, pad, port)
assert os.path.isfile(os.path.join(pad, "pad_chat.gd")) and os.path.isfile(os.path.join(pad, "modes", "scorefeed.cfg"))
json.dump(dict(port["switch_ids"], hit=port["switch_ids"][hit]), open(os.path.join(out, "switches.json"), "w"))
def vote(do, name, *more, **k):
    return dict({"on": [do] + list(more), "for": name, "votes": 6, "against": 2, "seconds": 12, "choices": 1 + len(more)}, **k)
M = "mode 0"
rounds = [vote(M, "GOLD RUSH", "award points", "handicap lights", seconds=9), vote("award points", "10% MORE POINTS", M)]
if not short:
    rounds += [vote("handicap points", "LOSE 10% OF THE SCORE", M), vote("award save", "15 SECOND BALL SAVE", M),
               vote("award ball", "ADD A BALL", M), vote("award extra", "EXTRA BALL", M)]
    if label.startswith("legends"):
        rounds += [vote("handicap flippers", "CROSSED FLIPPERS", M)]
    rounds += [vote("handicap lights", "LIGHTS OUT", M), vote("handicap lights", "LIGHTS OUT", M)]
if short == "end":
    rounds = [rounds[0], vote("award extra", "EXTRA BALL", M), vote("handicap lights", "LIGHTS OUT", M)]
rounds += [vote("award points", "10% MORE POINTS", M, "award save")]
json.dump(rounds, open(os.path.join(out, "rounds.json"), "w"))
PY
N=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))))' "$O/rounds.json")
n() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$O/switches.json" "$1"; }
S=
for k in $(seq 360); do
    S=$(bash "$L" take --any "$WHO" "votes $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
if [ "$TITLE" = looney ]; then
    export SPK_PAD_OVERLAY=$O/pad; T=$W/tools/spooky_emu; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log; DISPF=$SPK_RIG/display
    tap() { python3 "$T/sw.py" "$1" pulse "${2:-150}" > /dev/null 2>&1; }
    ask() { python3 "$T/spkctl.py" "$1" 2>&1; }
    plunge() { python3 "$T/sw.py" plunge > /dev/null 2>&1; }
    drain() { local k; for k in 12 20 28 12 20 18 12; do tap $k; sleep 0.5; done; python3 "$T/sw.py" drain > /dev/null 2>&1; }
    COIN=$(n coin); GRAB=1920x1080; WIDE=960
else
    export BOF_TITLE=$TITLE BOF_PAD_OVERLAY=$O/pad; T=$W/tools/bof_emu; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log; DISPF=$BOF_RIG/display
    tap() { bash "$T/ctl.sh" tap "$1" "${2:-150}" > /dev/null 2>&1; }
    ask() { bash "$T/ctl.sh" "$1" 2>&1; }
    plunge() { local k; k=$(n launch 2> /dev/null) && { tap "$k" 200; sleep 1; }; bash "$T/ctl.sh" plunge > /dev/null 2>&1; }
    drain() { bash "$T/ctl.sh" drain > /dev/null 2>&1; }
    COIN=$(n coin_1); GRAB=3840x1440; WIDE=1920   # the hidden display: the game stands somewhere in it
fi
START=$(n start); LEFT=$(n flipper_button_ll); HITN=$(n hit)
( while sleep 60; do bash "$L" use "$S" "$WHO" "votes $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=; FILM=; HITS=
off() {
    kill -INT $FILM; sleep 2; cp "$LOG" "$O/pad.log"; bash "$T/killgame.sh"; bash "$T/stop.sh"
    kill $KEEP $SRV $WP $HITS; bash "$L" release "$S" "$WHO"; rm -rf "$O/pad"
}
trap 'off > /dev/null 2>&1' EXIT
shot() { bash "$T/shot.sh" "$O/$1.png" > /dev/null 2>&1; }
count() { grep -acE "$1" "$LOG" 2>/dev/null; }
wl() { local i; for i in $(seq $(($2 * 4))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.25; done; return 1; }
more() { local i; for i in $(seq $(($3 * 4))); do [ "$(count "$1")" -gt "$2" ] && return 0; sleep 0.25; done; return 1; }
# lights lit on the board itself: every one it knows that is not black
lit() { ask leds | python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print(sum(1 for v in d.values() if v not in ("000000", "")))' 2>/dev/null; }
balls() { grep -a "num_balls\|ball(s) in play" "$LOG" | tail -1; }
no() { shot failed; say "FAIL $*"; grep -a "chat:" "$LOG" | tail -8; exit 3; }
# in {}: the script may change while it runs
{
python3 "$W/scripts/proof_pad2555_server.py" "$PORT" "$O" "$O/rounds.json" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
rm -f "$LOG"; say "rig $S, booting $TITLE"
timeout 2400 bash "$T/watch.sh" "$UPD" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
wl 'PadModes joined' 900 || no "boot: $(tail -2 "$O/boot.out")"
grep -qa "chat: votes are drawn" "$LOG" || no "pad_chat.gd did not join"
sleep 15
for k in $(seq 24); do tap "$COIN"; sleep 1.5; tap "$START" 200; sleep 6; [ "$(count 'game_start|ball_started|chat: the app has votes on')" -gt 0 ] && break; done
wl 'chat: the app has votes on' 30 || no "no game, or the app's votes were not heard"
sleep 4; plunge; say "playing"; shot size
ffmpeg -nostdin -loglevel error -y -f x11grab -draw_mouse 0 -framerate 20 -video_size "$GRAB" -i "$(cat "$DISPF")+0,0" \
    -vf scale=$WIDE:-2 -c:v libx264 -preset ultrafast -crf 20 "$O/film.mkv" > "$O/film.err" 2>&1 & FILM=$!
date +%s.%N > "$O/film.t0"
# a ball that hits something now and then: no ball search
( while sleep 4; do tap "$HITN"; sleep 3; tap 20; done ) & HITS=$!
for i in $(seq "$N"); do
    more 'chat: vote [0-9]+ is open' $((i - 1)) 120 || no "vote $i never opened"
    say "$(grep -aE 'chat: vote [0-9]+ is open' "$LOG" | tail -1 | cut -c21-)"
    D=$(count "chat: .*(done|not done -|mode started|did not start)")
    [ "$i" = 1 ] && sleep 1
    sleep 6; shot "v${i}_open"
    if [ "$i" = "$N" ]; then break; fi
    more "chat: .*(done|not done -|mode started|did not start)" "$D" 60 || no "vote $i: nothing was done"
    WHAT=$(grep -aE "chat: .*(done|not done -|mode started|did not start)" "$LOG" | tail -1 | cut -c21-)
    say "$WHAT"
    case $WHAT in
        *lights*done)
            G=$(count "lights are the game's again"); say "  $(grep -a "lights are out" "$LOG" | tail -1)"
            if [ "$((i + 1))" != "$N" ]; then sleep 2; say "  lights lit on the board: $(lit)"; shot "v${i}_dark"
            else
                kill $HITS; say "  the ball ends while they are out"; B=$(count ball_started); drain
            fi
            more "lights are the game's again" "$G" 30 || no "the lights were never given back"
            say "  $(grep -a "lights are the game" "$LOG" | tail -1)"; sleep 2; say "  lights lit on the board: $(lit)"
            if [ "$((i + 1))" = "$N" ]; then
                for k in $(seq 90); do [ "$(count ball_started)" -gt "$B" ] && break; [ $((k % 12)) = 0 ] && drain; sleep 1; done
                say "  $(grep -a "ball_started" "$LOG" | tail -1)"
                sleep 3; plunge; ( while sleep 4; do tap "$HITN"; sleep 3; tap 20; done ) & HITS=$!
            fi ;;
        *flippers*done)
            sleep 1; ask state > "$O/state_before.json"; tap "$LEFT" 200; ask state > "$O/state_crossed.json"; ;;
        *) sleep 1.5; shot "v${i}_won" ;;
    esac
done
say "the app is closed in the middle of vote $N"; kill $SRV; P0=$(count "score feed|chat:")
wl 'chat: the app is not there' 60 || no "it never stopped asking"
say "$(grep -a 'chat: the app is not there' "$LOG" | tail -1 | cut -c21-)"; sleep 5; shot gone
A=$(count "chat:"); for k in 1 2 3 4; do tap "$HITN"; sleep 3; done; shot plays_on
say "lines of chat since: $(($(count 'chat:') - A))"
grep -a "chat:\|GOLD RUSH\|LAST STAND" "$LOG" | cut -c1-190
say "script errors: $(cat "$LOG" "$O/boot.out" | grep -aciE 'SCRIPT ERROR|Parse Error')"
say "PASS $TITLE"
exit 0
}
