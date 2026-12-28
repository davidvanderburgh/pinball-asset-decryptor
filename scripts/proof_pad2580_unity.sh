#!/bin/bash
# proof_pad2580_unity.sh h78|ultraman|tcm|ed|scooby|bj <out dir> <feed port> [short] - chat's vote on a Unity game's rig (one
# slot, hidden, muted), as root in PAD-Runtime. The app's side is scripts/proof_pad2555_server.py: the real phone page, the
# real votes, a stand-in for Twitch's chat on this PC. A game is played; one vote after another is won by a mode of ours and
# by each thing this game offers; the ball ends while the lights are out; at last the app is closed in the middle of a vote
# and the game plays on. short: a mode, points and the lights;
# end: a mode, and the ball ends while the lights are out. NOFEED=<n>: the same game with no feed (the picture before), and the board every 10 s, n times.
# <out dir>/film.mkv is the whole game, server.jsonl the app's side, pad.log the game's.
set -u
TITLE=$1; O=$2; PORT=$3; SHORT=${4:-}; WHO=PAD-2580
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; T=$W/tools/spooky_emu
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Spooky"
(exec 3<> /dev/tcp/127.0.0.1/$PORT) 2>/dev/null && { echo "port $PORT is in use by another run"; exit 1; }
case $TITLE in                                            # the update, the port, a switch that scores
    h78) UPD=$I/code_H78.pkg; LABEL=halloween_78-1.18.1; HIT=slingl ;;
    ultraman) UPD=$I/code_UM.pkg; LABEL=ultraman-1.18; HIT=slingr ;;
    tcm) UPD=$I/tcm-1_00.pkg; LABEL=texas_chainsaw-1.00; HIT=sling_right_switch ;;
    ed) UPD=$I/2026.07.15.ed; LABEL=evil_dead-2026.07.15; HIT=spinner ;;
    scooby) UPD=$I/v2025.12.01.09.scooby; LABEL=scooby_doo-2025.12.01.09; HIT=left_sling ;;
    bj) UPD=$I/v2026.09.15.11.beetlejuice; LABEL=beetlejuice-2026.09.15.11; HIT=right_sling ;;
esac
rm -rf "$O"; mkdir -p "$O/src"
say() { echo "$(date +%H:%M:%S) $*"; }
python3 - "$W" "$LABEL" "$O" "$PORT" "$HIT" "$SHORT" "${NOFEED:-}" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import json, os, sys
root, label, out, feed, hit, short, nofeed = sys.argv[1:]
sys.path[:0] = [os.path.join(root, "tools", "spooky_emu", "modes"), root]
import mkspkmodes as mk
port, src, pad = mk.load_port(label), os.path.join(out, "src"), os.path.join(out, "pad")
def put(where, name, text):
    with open(os.path.join(where, name), "w", newline="\n") as f:
        f.write(text)
put(src, "title.cfg", "game = %s\n" % port["game"])
MODE = "name = %s\nstart = %s\nstart_count = 90\nshots = %s\npoints = 50000\nseconds = 14\ncomplete = 0\ncomplete_points = 0\n"
put(src, "1_rush.mode", MODE % ("GOLD RUSH", hit, hit))
put(src, "2_night.mode", MODE % ("LAST STAND", hit, hit) + "cooldown = 900\n")
problems = mk.check_modes(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
mk.stage(src, pad, port)
if not nofeed:
    put(os.path.join(pad, "modes"), "scorefeed.cfg", "feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (feed, label))
print("hit", port["switch_ids"][hit])
def vote(do, name, *more, **k):
    return dict({"on": [do] + list(more), "for": name, "votes": 6, "against": 2, "seconds": 12, "choices": 1 + len(more)}, **k)
M, N = "mode 0", "mode 1"
rounds = [vote(M, "GOLD RUSH", "award points", "handicap lights"), vote("award points", "10% MORE POINTS", M, seconds=8)]     # the film
if short == "end":
    rounds = rounds[:1]
if not short:
    rounds += [vote("handicap points", "LOSE 10% OF THE SCORE", M), vote("award save", "15 SECOND BALL SAVE", M),
               vote("award ball", "ADD A BALL", M), vote("award extra", "EXTRA BALL", M),
               vote("handicap flippers", "CROSSED FLIPPERS", M), vote(N, "LAST STAND", "award points"), vote(N, "LAST STAND", "award points")]
rounds += [vote("handicap lights", "LIGHTS OUT", M)] * (2 if not short else 1)
rounds += [vote("award points", "10% MORE POINTS", M, "award save")]
json.dump(rounds, open(os.path.join(out, "rounds.json"), "w"))
PY
LAST=0     # the vote whose lights are still out when the ball ends
HITN=$(sed -n 's/^hit //p' "$O/stage.txt")
N=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))))' "$O/rounds.json")
[ "$SHORT" = short ] || LAST=$((N - 1))
S=
for k in $(seq 360); do
    S=$(bash "$L" take --any "$WHO" "votes $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$O/pad
. "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log
sw() { python3 "$T/sw.py" "$@" > /dev/null 2>&1; }
tap() { sw "$1" pulse "${2:-150}"; }
ask() { python3 "$T/spkctl.py" "$1" 2>&1; }
drain() { tap "$HITN"; sleep 0.5; sw drain; }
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
# what the board itself has: lamps lit (every one that is not black), balls out
lit() { ask leds | python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print(sum(1 for v in d.values() if v != "000000"))' 2>/dev/null; }
balls() { python3 "$T/sw.py" --state 2>/dev/null | grep '^balls:'; }
coils() { ask state | python3 -c 'import json,sys; print([c[1] for c in json.loads(sys.stdin.read())["coils"]["last"] if c[2] == "flipper"][-2:])' 2>/dev/null; }
hits() { ( while sleep 4; do tap "$HITN"; done ) & HITS=$!; }
no() { shot failed; say "FAIL $*"; grep -a "chat:" "$LOG" | tail -8; exit 3; }
DONE="chat: .*(done$|not done -|mode started|did not start)"
# in {}: the script may change while it runs
{
python3 "$W/scripts/proof_pad2555_server.py" "$PORT" "$O" "$O/rounds.json" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
rm -f "$LOG"; say "rig $S, booting $TITLE"
timeout 3000 bash "$T/watch.sh" "$UPD" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
wl 'PadRuntime added' 1200 || no "boot: $(tail -2 "$O/boot.out")"
say "runtime joined"; sleep 20
B0='ball_start(ed)? \(|ball starting \('
for k in $(seq 30); do sw coin; sleep 1.5; sw start; sleep 6; [ "$(count "$B0|chat: the app has votes on")" -gt 0 ] && break; done
[ "$TITLE" = scooby ] && { sleep 3; sw launch; sleep 3; sw launch; }      # its character select waits for Launch
[ -n "${NOFEED:-}" ] || wl 'chat: the app has votes on' 40 || no "no game, or the app's votes were not heard"
sleep 4; sw launch; sw plunge; say "playing: $(balls)"; shot size
ffmpeg -nostdin -loglevel error -y -f x11grab -draw_mouse 0 -framerate 20 -video_size "${GRAB:-1920x1080}" -i "$(cat "$SPK_RIG/display")+0,0" \
    -vf scale=960:-2 -c:v libx264 -preset ultrafast -crf 20 "$O/film.mkv" > "$O/film.err" 2>&1 & FILM=$!
date +%s.%N > "$O/film.t0"
hits                                       # a ball that hits something now and then: no ball search, and points
if [ -n "${NOFEED:-}" ]; then sleep 24; shot before; sleep 5; shot before2; for k in $(seq "${NOFEED}"); do sleep 10; say "$(balls), lamps lit $(lit)"; done; say "lines of chat: $(count chat:)"; exit 0; fi
for i in $(seq "$N"); do
    more 'chat: vote [0-9]+ is open' $((i - 1)) 120 || no "vote $i never opened"
    say "$(grep -aE 'chat: vote [0-9]+ is open' "$LOG" | tail -1)"
    D=$(count "$DONE"); C=$(wc -l < "$LOG"); [ $i = "$LAST" ] || { sleep 8; shot "v${i}_open"; }
    if [ "$i" = "$N" ]; then break; fi
    [ $i = "$LAST" ] || say "  before: $(balls), lamps lit $(lit)"
    more "$DONE" "$D" 60 || no "vote $i: nothing was done"
    WHAT=$(grep -aE "$DONE" "$LOG" | tail -1)
    tail -n +"$C" "$LOG" | grep -a "chat:" | grep -av "is open" | cut -c1-200 | sed 's/^/  /'
    case $WHAT in
        *lights*done)
            G=$(count "lights are the game's again"); [ $i = "$LAST" ] || sleep 2; say "  lamps lit on the board: $(lit)"; [ $i = "$LAST" ] || shot "v${i}_dark"
            if [ $i = "$LAST" ]; then
                kill $HITS; say "  the ball ends while they are out"; B=$(count "$B0")
                [ "$SHORT" = end ] || for k in 1 2 3 4; do tap tilt 200; sleep 1; done; for k in $(seq 9); do drain; balls | grep -q " 0 in the shooter lane, 0 in play" && break; done; say "  $(balls)"
            fi
            more "lights are the game's again" "$G" 40 || no "the lights were never given back"
            say "  $(grep -a "lights are the game" "$LOG" | tail -1)"; sleep 2; say "  lamps lit on the board: $(lit)"; shot "v${i}_back"
            if [ $i = "$LAST" ]; then
                for k in $(seq 60); do [ "$(count "$B0")" -gt "$B" ] && break; [ $((k % 12)) = 0 ] && drain; sleep 1; done
                sleep 3; sw launch; sw plunge; hits
            fi ;;
        *flippers*done)
            sleep 1; kill $HITS; sleep 1
            say "  the left button fires $(tap lflip 200; sleep 0.3; coils)"; say "  the right button fires $(tap rflip 200; sleep 0.3; coils)"
            more "flippers are the game's again" 0 40 || no "the flippers were never given back"
            sleep 1; say "  given back, the left button fires $(tap lflip 200; sleep 0.3; coils)"; hits ;;
        *save*done)
            shot "v${i}_won"; B=$(count "$B0"); say "  the ball drains: $(drain; balls)"
            for k in $(seq 40); do balls | grep -q ' 0 in the shooter lane, 0 in play' || break; sleep 0.25; done
            sleep 4; say "  and is served again: $(balls); balls started since: $(($(count "$B0") - B))"; sw launch; sw plunge ;;
        *) sleep 1.5; shot "v${i}_won"; sleep 2; say "  after: $(balls)" ;;
    esac
done
say "the app is closed in the middle of vote $N"; kill $SRV
wl 'chat: the app is not there' 60 || no "it never stopped asking"
say "$(grep -a 'chat: the app is not there' "$LOG" | tail -1)"; sleep 5; shot gone
A=$(count "chat:"); for k in 1 2 3 4; do tap "$HITN"; sleep 3; done; shot plays_on
say "lines of chat since: $(($(count 'chat:') - A)); $(balls)"
say "faults: $(grep -acE 'chat: .*(Exception|Error)' "$LOG")"
say "PASS $TITLE"
exit 0
}
