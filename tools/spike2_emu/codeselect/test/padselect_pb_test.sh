#!/bin/bash
# padselect_pb.sh on a stand-in machine: small game folders and a menu program that writes a choice, under dash and
# under busybox with nothing but busybox's own tools.  pbiosw reads the rig's stand-in board when $PBIOSW names it.
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d /tmp/padselect_pb.XXXXXX)
trap 'kill $board 2>/dev/null; rm -rf "${T:?}"' EXIT
if [ -z "${1:-}" ]; then                # the two shells and the reader side by side
    pids=""; rc=0
    for part in dash busybox reader; do bash "$0" "$part" & pids="$pids $!"; done
    for p in $pids; do wait "$p" || rc=1; done
    [ "$rc" = 0 ] && echo OK || echo FAILED
    exit "$rc"
fi
board=""; ok=0; bad=0; how=""
check() { if eval "$2"; then ok=$((ok + 1)); else bad=$((bad + 1)); echo "FAILED ($how): $1"; fi; }

setup() {       # setup <the shell's path> <PATH>
    M=$T/$how; D=$M/game/demo; B=$M/game/padboot; W=$M/game/demo-2.0; RUNPATH=$2
    mkdir -p "$D/media" "$D/nvram" "$B/files/2.0/media" "$B/removed" "$B/media" "$M/tmp"
    echo one > "$D/nvram/scores"; echo same > "$D/media/a.png"; echo 1 > "$D/media/b.png"; echo x > "$D/media/gone.ogg"
    echo common > "$D/table.dat"; mkdir "$D/pad"; echo k > "$D/pad/k"
    for p in pinprog vidprog; do
        printf '#!/bin/bash\necho "%s 1.0 $* $(cat nvram/scores)" >> "$OUT"\n' $p > "$D/$p"
        printf '#!/bin/bash\necho "%s 2.0 $* $(cat nvram/scores) $LD_PRELOAD" >> "$OUT"\n' $p > "$B/files/2.0/$p"
        { echo "#!$1"; tail -n +2 "$HERE/padselect_pb.sh"; } > "$B/$p"
    done
    echo 2 > "$B/files/2.0/media/b.png"; echo 3 > "$B/files/2.0/media/new one.png"
    echo media/gone.ogg > "$B/removed/2.0.txt"
    echo "2.0 today" > "$B/builds.txt"
    printf 'image=stock|A|\nimage=2.0|B|\ntimeout=3\n' > "$B/images.conf"
    printf 'title=demo\nL=16\nR=18\nS=5\n' > "$B/launch.conf"
    cat > "$B/dpselect" <<'X'
#!/bin/bash
while [ $# -gt 0 ]; do [ "$1" = --out ] && out=$2; shift; done
read -r first; echo "$first" > "$TT/first_line"
[ -n "$SLOW" ] && sleep "$SLOW"
[ -n "$CARD" ] && printf %s "$CARD" > "$out"
[ -n "$MENU_DIES" ] && kill -9 $$
exit 0
X
    cat > "$B/pbiosw" <<'X'
#!/bin/bash
echo "$*" > "$TT/reader_args"; echo $$ > "$TT/reader_pid"; echo ready; exec sleep 60
X
    chmod -R +x "$B/pinprog" "$B/vidprog" "$B/dpselect" "$B/pbiosw" "$D/pinprog" "$D/vidprog" "$B/files/2.0/"*prog
    export TT=$M OUT=$M/out PADSELECT_DIR=$B PADSELECT_TMP=$M/tmp DISPLAY=:none PADSELECT_XWAIT=0
}
prog() { ( cd "$B" && exec env PATH="$RUNPATH" "./$@" ); }
power() { rm -f "$M"/tmp/padboot.* "$OUT"; }        # a new power-up
start() { power; CARD=$1 prog vidprog -2; PADSELECT_WAIT=2 prog pinprog -o log; }
out() { tr '\n' ';' < "$OUT"; }

tests() {
    start 0
    check "the first game plays ($(out))" '[ "$(out)" = "vidprog 1.0 -2 one;pinprog 1.0 -o log one;" ]'
    check "the reader gets the buttons" '[ "$(cat "$M/reader_args")" = "L=16 R=18 S=5 /dev/ttyACM0 /dev/ttyUSB0" ]'
    check "the menu reads the reader" '[ "$(cat "$M/first_line")" = ready ]'
    check "the reader is gone before the game" '! kill -0 "$(cat "$M/reader_pid")" 2>/dev/null'
    check "current is the first game" '[ "$(readlink "$B/current")" = "$D" ]'
    check "the version has its files" '[ "$(cat "$W/media/b.png" "$W/media/new one.png" | tr "\n" " ")" = "2 3 " ]'
    check "what it lacks is gone" '[ ! -e "$W/media/gone.ogg" ] && [ -e "$D/media/gone.ogg" ]'
    check "media is shared" '[ "$W/media/a.png" -ef "$D/media/a.png" ]'
    check "the rest is its own" '[ -e "$W/table.dat" ] && [ ! "$W/table.dat" -ef "$D/table.dat" ] && [ ! "$W/pinprog" -ef "$B/files/2.0/pinprog" ]'
    check "the first game's mods are not in it" '[ ! -e "$W/pad" ]'
    ino=$(stat -c %i "$W/pinprog")
    start 1
    check "the pick plays, both programs ($(out))" '[ "$(out)" = "vidprog 2.0 -2 one ;pinprog 2.0 -o log one ;" ]'
    check "current is the pick" '[ "$(readlink "$B/current")" = "$W" ]'
    check "the folder is made once" '[ "$(stat -c %i "$W/pinprog")" = "$ino" ]'
    echo two > "$W/nvram/scores"
    check "settings are apart" '[ "$(cat "$D/nvram/scores")" = one ]'
    rm -f "$OUT"; CARD=0 prog vidprog -2
    check "a program the machine starts again goes on with the pick ($(out))" '[ "$(out)" = "vidprog 2.0 -2 two ;" ]'

    power; ( PADSELECT_WAIT=1 prog pinprog -o log ) & SLOW=2 CARD=1 prog vidprog -2; wait $!
    check "pinprog waits for a menu that is up ($(out))" '[ "$(sort "$OUT" | tr "\n" ";")" = "pinprog 2.0 -o log two ;vidprog 2.0 -2 two ;" ]'
    power; PADSELECT_WAIT=1 prog pinprog -o log
    check "no menu: the first game ($(out))" '[ "$(out)" = "pinprog 1.0 -o log one;" ]'
    CARD=1 prog vidprog -2
    check "and a late menu does not split the two ($(out))" '[ "$(out)" = "pinprog 1.0 -o log one;vidprog 1.0 -2 one;" ]'
    MENU_DIES=1 start "" 2>/dev/null
    check "a menu that dies: the first game" '[ "$(out)" = "vidprog 1.0 -2 one;pinprog 1.0 -o log one;" ]'
    start 7
    check "no such card: the first game" '[ "$(out)" = "vidprog 1.0 -2 one;pinprog 1.0 -o log one;" ]'

    mkdir -p "$D/pad/vm"; echo so > "$D/pad/padvm_pbio.so"; md5sum < "$W/pinprog" | cut -d' ' -f1 > "$D/pad/pinprog.md5"
    start 1 2>/dev/null
    check "a mode made for this version comes with it ($(out))" 'out | grep -q "pinprog 2.0 -o log two $D/pad/padvm_pbio.so"'
    rm -rf "${D:?}/pad"

    echo 22 > "$B/files/2.0/media/b.png.new"; mv "$B/files/2.0/media/b.png.new" "$B/files/2.0/media/b.png"
    echo "2.0 tomorrow" > "$B/builds.txt"; start 1
    check "a new build makes the folder again, settings kept" '[ "$(cat "$W/media/b.png" "$W/nvram/scores" | tr "\n" " ")" = "22 two " ]'
    ino=$(stat -c %i "$W/pinprog"); sleep 1.1; cp "$B/builds.txt" "$B/b2"; mv "$B/b2" "$B/builds.txt"; start 1
    check "the same stick again makes it again" '[ "$(stat -c %i "$W/pinprog")" != "$ino" ]'
    mv "$W" "$W.old"; start 1
    check "power lost between two steps: settings still there" '[ "$(cat "$W/nvram/scores")" = two ]'
    mkdir -p "$B/files/3.0"; cp "$B/files/2.0/"*prog "$B/files/3.0/"; echo "3.0 x" > "$B/builds.txt"
    sed -i 's/^image=2.0/image=3.0/' "$B/images.conf"; start 1
    check "a version taken out leaves only its settings" '[ "$(ls "$W")" = nvram ] && [ "$(cat "$W/nvram/scores")" = two ] && [ -x "$M/game/demo-3.0/pinprog" ]'
    cp -r "$B/files/3.0" "$B/files/4.0"; echo three > "$M/game/demo-3.0/nvram/scores"
    echo "4.0 x" > "$B/builds.txt"; echo "4.0 3.5 3.0" > "$B/carry.txt"; sed -i 's/^image=3.0/image=4.0/' "$B/images.conf"; start 1
    check "an updated version goes on with its own scores" '[ "$(cat "$M/game/demo-4.0/nvram/scores")" = three ]'
    rm "$B/carry.txt"
    rm -rf "${B:?}/files"; echo "3.0 later" > "$B/builds.txt"; start 1
    check "a version that cannot be made: the first game" '[ "$(out)" = "vidprog 1.0 -2 one;pinprog 1.0 -o log one;" ]'
    rm "$B/dpselect"; start 1
    check "no menu program: the first game" '[ "$(out)" = "vidprog 1.0 -2 one;pinprog 1.0 -o log one;" ]'
}

if [ "$1" = dash ] && d=$(command -v dash); then how=dash; setup "$d" "$PATH"; tests; fi
if [ "$1" = busybox ] && b=$(command -v busybox); then
    how=busybox; mkdir -p "$T/bb"
    for a in $("$b" --list); do ln -s "$b" "$T/bb/$a"; done
    ln -s "$(command -v bash)" "$T/bb/bash"
    setup "$T/bb/sh" "$T/bb"; tests
fi

if [ "$1" = reader ] && [ -x "${PBIOSW:-}" ]; then
    how=reader; R=$T/rig; mkdir -p "$R"; E=$HERE/../../pbio_emu
    PBIO_TITLE=abba python3 "$E/pbioboard.py" "$R" > "$R/log" 2>&1 & board=$!
    for _ in $(seq 50); do [ -s "$R/usb.tty" ] && [ -S "$R/ctl.sock" ] && break; sleep 0.1; done
    say() { python3 - "$R/ctl.sock" "$@" <<'P'
import socket, sys
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall((" ".join(sys.argv[2:]) + "\n").encode()); s.recv(999)
P
    }
    "$PBIOSW" L=16 R=18 S=5 "$(cat "$R/acm.tty")" "$(cat "$R/usb.tty")" > "$R/lines" 2>"$R/err" & r=$!
    sleep 1; say tap 16 200; sleep 0.5; say sw 5 1; sleep 0.4; say sw 5 0; sleep 0.4; say sw 17 1; sleep 0.3; say sw 18 1; sleep 0.4
    kill $r; wait $r 2>/dev/null
    got=$(tr '\n' ';' < "$R/lines")
    check "the board's buttons ($got $(head -c 300 "$R/err"))" 'case "$got" in *"ready;"*"sw L 1;sw L 0;sw S 1;sw S 0;sw R 1;") true ;; *) false ;; esac'
fi
echo "$1: $ok ok, $bad failed"
[ "$bad" = 0 ] || { echo FAILED; tail -20 "$T"/*/game/padboot/padselect.log 2>/dev/null; exit 1; }
