#!/bin/bash
# machine_sim.sh <stock update> [<work dir>] - the Spooky multi-boot proven in the rig, end to
# end (PAD-980, MULTIBOOT.md): a marked build of the update (spkmarkmod.py) and the stock one
# made into ONE multi-boot update (mkspkmulti.py), installed into a /game of its own (<work
# dir>/game, the slot's settings copied in - PAD-1755) the way the title's own install
# leaves it, then two power-ups through the title's start command
# (run_game.sh, SPK_MACHINE=1: /game is one file system, as on the cabinet):
#
#   1  the launcher moves pad/ to /game/pad, makes b1, the menu comes up on the screen with
#      the board's buttons (shot menu.png); RIGHT + START on the board pick b1; the game
#      reaches attract running /game/pad/b1/uptest/main.x86_64, the paths showing b1's files
#      (shot attract.png)
#   2  the next power-up: nobody presses, the countdown boots the remembered b1, b1 is not
#      made again
#
# MSIM_EXTRA=<update of another game of the family> (PAD-997: an Ultraman stock update and a
# Halloween one) makes that update build 1 instead of the marked copy; then power-up 1 also
# checks that the stock game's own settings and scores were kept aside and the other game's
# scores came from its build, and a power-up 3 (LEFT + START: back to b0) that the stock
# game's came back.
#
# As root in the rig's distro, with PAD_SLOT set to a slot you took (riglock.sh).  Prints
# PASS / FAIL lines and "machine_sim: PASS" at the end.  The shots and logs are in <work dir>
# (default /var/tmp/pad_spooky/msim<slot>).
set -u
T=$(cd "$(dirname "$0")" && pwd)
. "$T/spkpath.sh"
UPD=$(realpath "${1:?usage: machine_sim.sh <stock update> [work dir]}")
W=${2:-$SPK_ROOT/msim$SPK_SLOT}
[ "$(id -u)" = 0 ] || { echo "machine_sim: run as root" >&2; exit 2; }
[ -n "${PAD_SLOT:-}" ] && [ "$PAD_SLOT" != 0 ] || { echo "machine_sim: set PAD_SLOT to a slot you took (riglock.sh take --any)" >&2; exit 2; }
FAILS=0
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
mkdir -p "$W"

# ---- the inputs --------------------------------------------------------------------
echo "== prepare the stock build (the rig's settings for the title)"
BUILD=$(bash "$T/prepare.sh" "$UPD" | sed -n 's/^build=//p')
[ -n "$BUILD" ] || { echo "machine_sim: prepare.sh failed" >&2; exit 1; }
TITLE=$(cat "$SPK_CACHE/$BUILD/.pad_title")
LAYOUT=$(python3 "$T/spktitles.py" get "$TITLE" layout)
echo "build $BUILD, title $TITLE, layout $LAYOUT"
echo "== the marked build and the multi-boot update"
rm -rf "$W/mod" "$W/multi" "$W/update"
EXTRA=${MSIM_EXTRA:+$(realpath "$MSIM_EXTRA")}
if [ -n "$EXTRA" ]; then
    MOD=$EXTRA
    NAMES=("STOCK;OTHER GAME" "as shipped;$(basename "$EXTRA")")
else
    MOD=$(python3 "$T/spkmarkmod.py" "$UPD" "$W/mod" "PAD-980 marked build" | tail -1) && [ -f "$MOD" ] || { echo "machine_sim: spkmarkmod failed" >&2; exit 1; }
    NAMES=("STOCK;MARKED" "as shipped;PAD-980 marked build")
fi
SEL=$(bash "$T/ensurespkselect.sh" x "$W/sel" | sed -n 's/^\[selector\] menu program: //p')
[ -n "$SEL" ] || { echo "machine_sim: no menu program" >&2; exit 1; }
mkdir -p "$W/multi"
python3 "$T/mkspkmulti.py" build --primary "$UPD" --extra "$MOD" --out "$W/multi" --selector-dir "$SEL" \
    --timeout 20 --titles "${NAMES[0]}" --subtitles "${NAMES[1]}" \
    --cache-dir "$W/cache" || { echo "machine_sim: the build failed" >&2; exit 1; }
MULTI=$W/multi/$(basename "$UPD")
python3 "$T/mkspkmulti.py" verify --zip "$MULTI" && pass "the update verifies" || fail "verify"

# ---- the install, as the title's own leaves it --------------------------------------
echo "== install it into the proof's /game ($W/game)"
NV=$SPK_ROOT/nv$SPK_SLOT/$TITLE
# PAD-1755: the install is the proof's, in its work folder - never the slot's settings
# folder, where the launcher's pad/b0 (the stock game whole: 5 GB for Beetlejuice) stayed
# for good when a run was killed (17.8 GB in nv1).  It starts with the slot's saved
# settings and scores, as a machine that is updated has them, so the checks that the stock
# game's own are kept aside have something to keep; what the proof's game writes stays here.
GD=$W/game
rm -rf --one-file-system "$GD"
mkdir -p "$GD"
[ -d "$NV/game" ] && tar -C "$NV/game" --exclude=./pad --exclude=./backup --exclude=./code/uptest \
    --exclude=./code/assets -cf - . | tar -C "$GD" -xf -
export SPK_GAME_DIR=$GD
# On the way out (pass, fail or killed) the install goes, with the update builds in $W; the
# shots and logs stay.  MSIM_KEEP=1 keeps it all.  A run killed outright leaves it in $W,
# which Manage disk space lists as a leftover and the space keeper removes.
msim_tidy() {
    [ "${MSIM_KEEP:-0}" = 1 ] && return
    bash "$T/stop.sh" >/dev/null 2>&1; bash "$T/killgame.sh" >/dev/null 2>&1
    rm -rf --one-file-system "$GD" "$W/mod" "$W/multi" "$W/update" "$W/cache" "$W/sel"
}
trap msim_tidy EXIT
mkdir -p "$W/update" "$GD/code/uptest"
TAR=$(cd "$T" && python3 -c "import sys, mkspkmulti as m; print(m.SpkUpdate(sys.argv[1]).tar_path(sys.argv[2]))" "$MULTI" "$W/cache" | tail -1)
tar -xf "$TAR" -C "$W/update" || { echo "machine_sim: cannot unpack the update" >&2; exit 1; }
if [ "$LAYOUT" = flat ]; then
    cp -a "$W/update/." "$GD/code/uptest/"            # .profile: gcp -rf /game/update/* uptest/
else
    cp -a "$W/update/uptest/." "$GD/code/uptest/"
    case "$TITLE" in
        h78|um)   # the helper moves only what the update carries: the stock assets and config stay
            for d in assets config; do
                [ -d "$SPK_CACHE/$BUILD/$d" ] && cp -al "$SPK_CACHE/$BUILD/$d" "$GD/code/$d"
            done ;;
        *)        # the profile empties them and copies the update's (it has none)
            mkdir -p "$GD/code/assets" "$GD/code/config" ;;
    esac
fi
chmod +x "$GD/code/uptest/main.x86_64"
touch "$GD/code/uptest/.update_file"
rm -rf "$W/update"
head -3 "$GD/code/uptest/main.x86_64" | grep -q "multi-boot launcher" && pass "uptest/main.x86_64 is the launcher" \
    || fail "uptest/main.x86_64 is not the launcher"

ctl() { python3 -c "
import socket, sys
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall((sys.argv[2] + '\n').encode()); s.recv(200)" \
    "$SPK_RIG/ctl.sock" "$1"; }
sw_of() { sed -n "s/^$1=//p" "$GD/pad/spk.conf" | tail -1; }
power_up() {    # power_up <n> <press: yes|no>
    local n=$1 press=$2 log=$GD/pad/padselect.log i
    echo "== power-up $n"
    rm -f "$W/run$n.out"
    # the last power-up's log would answer for this one before the launcher rotates it
    [ -f "$log" ] && mv -f "$log" "$W/padselect$((n - 1)).log"
    SPK_MACHINE=1 bash "$T/run_game.sh" "$BUILD" > "$W/run$n.out" 2>&1 &
    local rg=$!
    for i in $(seq 1 600); do
        grep -qs "^.* menu: " "$log" && break
        kill -0 $rg 2>/dev/null || break
        sleep 0.2
    done
    if grep -qs " menu: " "$log"; then
        pass "$n: the menu is up ($(grep -o 'menu: .*' "$log"))"
        sleep 3
        bash "$T/shot.sh" "$W/menu$n.png" >/dev/null 2>&1 || ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 \
            -i "$(cat "$SPK_RIG/display")+0,0" -frames:v 1 "$W/menu$n.png"
        if [ "$press" = yes ]; then
            ctl "tap $(sw_of R) 300"; sleep 1.0
            ctl "tap $(sw_of S) 600"
        fi
    else
        fail "$n: no menu (padselect.log: $(tail -3 "$log" 2>/dev/null | tr '\n' '|'))"
    fi
    wait $rg
    echo "run_game: $(tail -1 "$W/run$n.out")"
}

# ---- 1 ------------------------------------------------------------------------------
G=$GD
STOCK_SCORES=$(cat "$G/highscores.config" 2>/dev/null)
power_up 1 yes
L=$GD/pad/padselect.log
[ -d "$GD/pad/b1" ] && [ ! -e "$GD/code/uptest/pad" ] && grep -q "moved there from the update" "$L" \
    && pass "1: pad/ moved to /game/pad, b1 made" || fail "1: pad/b1 ($(ls "$GD" | tr '\n' ' '))"
grep -q "buttons: .* reader pid" "$L" \
    && pass "1: $(grep -o 'buttons: .*' "$L")" || fail "1: no button reader"
grep -q "choice '1'" "$L" && pass "1: RIGHT + START on the board picked card 1" || fail "1: the pick ($(grep -o "choice '.*'" "$L"))"
p=$(spk_game_pid)
exe=$(readlink "/proc/$p/exe" 2>/dev/null)
case "$exe" in */pad/b1/uptest/main.x86_64) pass "1: the game runs $exe";; *) fail "1: the game runs '$exe' (pid $p)";; esac
spk_attract && pass "1: $TITLE in attract" || fail "1: no attract"
# the links name /game/..., which only the game's mount namespace has: read them as it would
if [ -n "$EXTRA" ]; then
    other=$(sed -n 's/^title=b1 //p' "$G/pad/spk.conf"); mine=$(sed -n 's/^title=b0 //p' "$G/pad/spk.conf")
    grep -q "^own=" "$G/pad/spk.conf" && [ -n "$other" ] && [ "$other" != "$mine" ] \
        && pass "1: spk.conf names two games (b0 $mine, b1 $other)" || fail "1: spk.conf names no two games"
    [ "$(cat "$G/pad/home_owner" 2>/dev/null)" = "$other" ] \
        && [ "$(cat "$G/pad/home_$mine/highscores.config" 2>/dev/null)" = "$STOCK_SCORES" ] \
        && pass "1: $mine's settings and scores kept in pad/home_$mine ($(ls "$G/pad/home_$mine" | tr '\n' ' '))" \
        || fail "1: $mine's files not kept ($(ls "$G/pad" | tr '\n' ' '))"
    grep -q "home: highscores.config from b1's" "$L" && pass "1: $other's scores started from its own build's defaults" \
        || fail "1: no seed ($(grep -o 'home: .*' "$L" | tr '\n' '|'))"
    dll=uptest/main_Data/Managed/Assembly-CSharp.dll
    [ -f "$G/pad/b1/$dll" ] && ! cmp -s "$G/pad/b0/$dll" "$G/pad/b1/$dll" \
        && pass "1: b1 runs the other game's own code" || fail "1: b1's code is b0's"
else
    lk=$(readlink "$GD/code/uptest/PAD_MULTIBOOT_MARK")
    [ "$lk" = /game/pad/live/uptest/PAD_MULTIBOOT_MARK ] && [ "$(readlink "$GD/pad/live")" = b1 ] \
        && [ "$(cat "$GD/pad/b1/uptest/PAD_MULTIBOOT_MARK" 2>/dev/null)" = "PAD-980 marked build" ] \
        && pass "1: uptest shows b1's own file (-> $lk, live = b1)" || fail "1: uptest does not show b1's mark ('$lk')"
fi
sleep 5
bash "$T/shot.sh" "$W/attract1.png" >/dev/null 2>&1 && pass "1: shot $W/attract1.png"
bash "$T/stop.sh" >/dev/null 2>&1; bash "$T/killgame.sh" >/dev/null 2>&1

# ---- 2 ------------------------------------------------------------------------------
power_up 2 no
L=$GD/pad/padselect.log
grep -q "making it" "$L" && fail "2: b1 made again" || pass "2: b1 not made again"
grep -q "starting b1" "$L" && pass "2: the countdown booted the remembered b1" || fail "2: $(grep -o 'starting .*' "$L")"
spk_attract && pass "2: $TITLE in attract" || fail "2: no attract"
bash "$T/stop.sh" >/dev/null 2>&1; bash "$T/killgame.sh" >/dev/null 2>&1
cp "$GD/pad/padselect.log" "$W/padselect2.log" 2>/dev/null

# ---- 3 (two games): LEFT + START, back to the stock game and its own files ---------
if [ -n "$EXTRA" ]; then
    OTHER_SCORES=$(cat "$G/highscores.config" 2>/dev/null)
    echo "== power-up 3"
    L=$G/pad/padselect.log
    [ -f "$L" ] && mv -f "$L" "$W/padselect2b.log"
    SPK_MACHINE=1 bash "$T/run_game.sh" "$BUILD" > "$W/run3.out" 2>&1 &
    rg=$!
    for i in $(seq 1 600); do grep -qs " menu: " "$L" && break; kill -0 $rg 2>/dev/null || break; sleep 0.2; done
    sleep 3
    ctl "tap $(sw_of L) 300"; sleep 1.0; ctl "tap $(sw_of S) 600"
    wait $rg
    grep -q "starting b0" "$L" && pass "3: LEFT + START booted b0" || fail "3: $(grep -o 'starting .*' "$L")"
    [ "$(cat "$G/highscores.config" 2>/dev/null)" = "$STOCK_SCORES" ] && [ "$(cat "$G/pad/home_owner")" = "$mine" ] \
        && [ "$(cat "$G/pad/home_$other/highscores.config" 2>/dev/null)" = "$OTHER_SCORES" ] \
        && pass "3: $mine's own scores back in /game, $other's kept in pad/home_$other" \
        || fail "3: the files ($(ls "$G" | tr '\n' ' '); pad: $(ls "$G/pad" | tr '\n' ' '))"
    spk_attract && pass "3: $mine in attract" || fail "3: no attract"
    sleep 5
    bash "$T/shot.sh" "$W/attract3.png" >/dev/null 2>&1 && pass "3: shot $W/attract3.png"
    bash "$T/stop.sh" >/dev/null 2>&1; bash "$T/killgame.sh" >/dev/null 2>&1
    cp "$L" "$W/padselect3.log" 2>/dev/null
fi

echo "machine_sim: $([ $FAILS = 0 ] && echo PASS || echo "$FAILS FAILED") ($TITLE, shots in $W)"
exit $((FAILS > 0))
