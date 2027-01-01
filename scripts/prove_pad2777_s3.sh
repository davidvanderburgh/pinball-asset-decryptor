#!/bin/bash
# PAD-2777: a hidden, muted AC/DC remastered (Spike 3) for scripts/prove_pad2777.py; root, in PAD-Runtime.
#   prove_pad2777_s3.sh take <out>                 a free ad-hoc slot with the seed settings
#   prove_pad2777_s3.sh play <out> <name> <balls>  boot, show the menu page, start a game, drain <balls> balls
#   prove_pad2777_s3.sh give <out>                 end the game, remove the slot
W=$(cd "$(dirname "$0")/.." && pwd); E3=$W/tools/spike3_emu; OUT=$2; G=ac_dc_remastered
CARD=${PAD2777_CARD3:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/Stern/spike3/$G-0_87_0_spike3.Release.64G.sdcard-secure.raw}
case "$(readlink -f "$CARD")" in /mnt/d/*) echo "no card is read off D:"; exit 1;; esac
if [ "$1" = take ]; then
    TREE=$(python3 "$E3/s3store.py" path "$CARD") || { echo "the card is not in the store"; exit 1; }
    S=$(bash "$E3/s3slot.sh" free); echo "$S" > "$OUT/slot"
fi
S=$(cat "$OUT/slot" 2>/dev/null); case "$S" in [6-9]|[1-9][0-9]) ;; *) echo "no ad-hoc slot"; exit 1;; esac
SD=/var/tmp/pad-s3/slot$S; NV=$SD/data.up/nv/$G; P="python3 $E3/s3press.py"
case "$1" in
take)
    mkdir -p "$NV" && cp -r /var/tmp/pad2777-seed/$G/. "$NV/" && touch "$SD/pad2777" && echo "$TREE/rootfs $NV" > "$OUT/root";;
give)
    [ -e "$SD/pad2777" ] || { echo "already given back"; exit 0; }
    for i in $(seq 25); do pkill -f "prove_pad2777_s3.sh play $OUT " || break; sleep 1; done
    bash "$E3/s3launch.sh" --stop "$S" 2>&1 | tail -1; sleep 2
    rm -rf --one-file-system "$SD";;
play)
    N=$3; F=$OUT/$N; L=$F.run.log
    shot() { local f; f=$(ls -t "$SD"/frames/*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$1"; }
    PAD_LABEL=PAD-2777 PAD_HIDDEN=1 bash "$E3/s3run.sh" "$CARD" --slot "$S" --bus --bridge --secs 1500 > "$L" 2>&1 < /dev/null &
    RUN=$!; trap 'bash "$E3/s3launch.sh" --stop "$S" > /dev/null 2>&1; wait $RUN' EXIT
    cd "$E3"; echo "booting"; sleep 50
    timeout 100 python3 - "$S" "$F.menu.png" <<'END'
import sys
sys.path.insert(0, ".")
import s3menuwalk as m
game = m.Game(sys.argv[1])
walker = m.Walker(game, print)
PLAY, BALLS, ROW = "Game Play Settings", "Player and Ball Settings", "Balls per Game"
walker.known += [m.ADJUSTMENTS, PLAY, BALLS]


def walk(_page, _row, again=False):
    walker.press(m.SELECT)
    game.sleep(m.SPLASH_S)
    if not (again and walker.locate([m.MAIN])):
        walker.press(m.SELECT)
    for here, there in ((m.MAIN, m.ADJUSTMENTS), (m.ADJUSTMENTS, PLAY), (PLAY, BALLS)):
        walker.enter(here, there, there)
    walker.pick(BALLS, ROW)


walker.walk = walk
print("menu:", walker.read(sys.argv[2], [BALLS, ROW]) or "shown", "| back out:", walker.out())
END
    $P coin "$S" 4; sleep 2; $P sw "$S" "START BUTTON"; sleep 6; $P plunge "$S"; sleep 6
    shot "$F.start.png"; touch "$F.inplay"; for i in $(seq 120); do [ -e "$F.go" ] && break; sleep 1; done
    for b in $(seq "$4"); do
        kill -0 $RUN 2>/dev/null || { echo "the game ended before ball $b"; exit 1; }
        sleep 18        # the ball save runs out
        shot "$F.ball$b.png"; $P drain "$S" | tail -1; sleep 10; $P plunge "$S" | tail -1; sleep 4
    done
    shot "$F.end.png"; echo "played $4";;
esac
