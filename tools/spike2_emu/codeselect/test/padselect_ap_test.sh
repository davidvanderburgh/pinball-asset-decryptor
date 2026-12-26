#!/bin/bash
# padselect_ap.sh on a stand-in machine: a small game folder, a menu program that writes a choice, real binds in a
# private mount view.  Needs no game, no X and no root (a user namespace stands in); exit 77 when this Linux gives none.
HERE=$(cd "$(dirname "$0")/.." && pwd)
if [ "${1:-}" != inside ]; then
    unshare -rm true 2>/dev/null || { echo "no mount namespace here"; exit 77; }
    exec unshare -rm bash "$0" inside
fi
T=$(mktemp -d /tmp/padselect_ap.XXXXXX)
trap 'rm -rf "${T:?}"' EXIT
D=$T/game/demo; B=$D/pad/boot; K=$T/game/pad_boot
ok=0; bad=0
check() { if eval "$2"; then ok=$((ok + 1)); else bad=$((bad + 1)); echo "FAILED: $1"; fi; }

mkdir -p "$D/assets" "$D/config" "$B/files/2.0/config" "$B/removed" "$B/media" "$T/game/local_config"
echo one > "$T/game/local_config/scores"
echo 1.0 > "$D/version"; echo same > "$D/assets/a.png"; echo cfg1 > "$D/config/machine.yaml"; echo x > "$D/gone.py"
echo common > "$D/common.py"; ln -s "$T/game/local_config" "$D/local_config"
cp /bin/sleep "$D/apiav"
echo 2.0 > "$B/files/2.0/version"; echo cfg2 > "$B/files/2.0/config/machine.yaml"; echo new > "$B/files/2.0/new.py"
cp /bin/sleep "$B/files/2.0/apiav"; chmod -x "$B/files/2.0/apiav"
echo gone.py > "$B/removed/2.0.txt"
echo "2.0 today" > "$B/builds.txt"
printf 'image=stock|A|\nimage=2.0|B|\ntimeout=3\n' > "$B/images.conf"
printf 'L=SD0\nR=SD1\nS=SD8\n' > "$B/launch.conf"
cp "$HERE/padselect_ap.sh" "$B/padselect.sh"
cat > "$B/dpselect" <<'X'
#!/bin/bash
while [ $# -gt 0 ]; do [ "$1" = --out ] && out=$2; shift; done
head -1 > "$TT/first_line"
[ -n "$PICK" ] && printf %s "$PICK" > "$out"
[ -n "$MENU_DIES" ] && kill -9 $$
exit 0
X
cat > "$T/reader" <<'X'
#!/bin/bash
echo "$*" > "$TT/reader_args"; echo $$ > "$TT/reader_pid"; echo ready; exec sleep 60
X
chmod +x "$T/reader"
export TT=$T PADSELECT_PROCSW=$T/reader
menu() { rm -f "$B/start"; PICK=$1 bash "$B/padselect.sh" menu; }
run() { unshare -m --propagation slave /bin/bash "$B/padselect.sh" run 2.0 "$D" "$@"; }

menu 0
check "the first game leaves no name" '[ ! -e "$B/start" ]'
check "the reader gets the buttons" '[ "$(cat "$T/reader_args")" = "L=SD0 R=SD1 S=SD8" ]'
check "the menu reads the reader" '[ "$(cat "$T/first_line")" = ready ]'
check "the reader is gone before the game" '! kill -0 "$(cat "$T/reader_pid")" 2>/dev/null'
W=$B/builds/2.0
check "the version's folder has its files" '[ "$(cat "$W/version" "$W/new.py")" = "2.0
new" ]'
check "what it lacks is gone" '[ ! -e "$W/gone.py" ] && [ -e "$D/gone.py" ]'
check "media is shared" '[ "$W/assets/a.png" -ef "$D/assets/a.png" ]'
check "everything else is its own" '[ ! "$W/common.py" -ef "$D/common.py" ] && [ ! "$W/version" -ef "$B/files/2.0/version" ]'
check "the settings link points where it did" '[ "$(readlink "$W/local_config")" = "$T/game/local_config" ]'
check "its programs run" '[ -x "$W/apiav" ]'
check "the menu is not in it" '[ ! -e "$W/pad/boot" ]'

menu 1
check "the pick is handed over" '[ "$(cat "$B/start")" = 2.0 ]'
check "its settings start as the first game's" '[ "$(cat "$K/2.0/local_config/scores")" = one ]'
out=$(run bash -c 'echo "$PAD_BOOT $(cat version config/machine.yaml | tr "\n" " ")"; echo two > local_config/scores; echo w >> common.py')
check "the version runs in the game's place ($out)" '[ "$out" = "2.0 2.0 cfg2 " ]'
check "the first game's settings stay" '[ "$(cat "$T/game/local_config/scores")" = one ]'
check "the version keeps its own" '[ "$(cat "$K/2.0/local_config/scores")" = two ]'
check "nothing is written through" '[ "$(cat "$D/common.py")" = common ]'
check "the first game's folder is untouched outside" '[ "$(cat "$D/version")" = 1.0 ]'
menu 1
check "its settings are not copied again" '[ "$(cat "$K/2.0/local_config/scores")" = two ]'

"$D/apiav" 300 >/dev/null 2>&1 &
old=$!
ino=$(stat -c %i "$W/apiav")
out=$(run bash -c 'sleep 0.5; for p in /proc/[0-9]*; do e=$(readlink $p/exe); [ "$(basename "$e")" = apiav ] && { [ "$(stat -Lc %i $p/exe)" = '"$ino"' ] && echo "new $(tr "\0" " " < $p/cmdline)"; kill ${p#/proc/}; }; done')
check "the video player is the version's own ($out)" '[ "$out" = "new '"$D"'/apiav 300 " ]'
check "the first game's player is stopped" '! kill -0 $old 2>/dev/null'

mv "$W" "$W.away"
out=$(run bash -c 'echo "$PAD_BOOT $(cat version)"')
check "no folder: the first game ($out)" '[ "$out" = "stock 1.0" ]'
check "and nothing says the version plays" '[ ! -e "$B/start" ]'
mv "$W.away" "$W"
MENU_DIES=1 menu "" 2>/dev/null
check "a menu that dies: the first game" '[ ! -e "$B/start" ]'
menu 7
check "no such card: the first game" '[ ! -e "$B/start" ]'
PADSELECT_UNSHARE=false menu 1
check "no private view: the first game" '[ ! -e "$B/start" ]'
mv "$T/game/local_config" "$T/lc"; menu 1
check "no settings folder: the first game" '[ ! -e "$B/start" ]'
mv "$T/lc" "$T/game/local_config"
echo 2.1 > "$B/files/2.0/version"; echo "2.0 tomorrow" > "$B/builds.txt"; menu 1
check "a new build makes the folder again" '[ "$(cat "$W/version")" = 2.1 ]'
check "and keeps the settings" '[ "$(cat "$K/2.0/local_config/scores")" = two ]'
mkdir -p "$B/files/2.2"; echo 2.2 > "$B/files/2.2/version"; : > "$B/removed/2.2.txt"; echo "2.2 today" > "$B/builds.txt"
echo "2.2 2.1 2.0" > "$B/carry.txt"; sed -i 's/^image=2.0/image=2.2/' "$B/images.conf"; menu 1
check "an updated version goes on with its own scores" '[ "$(cat "$K/2.2/local_config/scores")" = two ]'
rm "$B/carry.txt"; sed -i 's/^image=2.2/image=2.0/' "$B/images.conf"
rm -rf "${B:?}/files"; echo "2.0 later" > "$B/builds.txt"; menu 1
check "a version that cannot be made: the first game" '[ ! -e "$B/start" ]'
rm "$B/dpselect"; menu 1
check "no menu program: the first game" '[ ! -e "$B/start" ]'

echo "$ok ok, $bad failed"
[ "$bad" = 0 ] && echo OK || { echo FAILED; tail -20 "$K/padselect.log"; exit 1; }
