#!/bin/bash
# padselect_s3_test.sh - the Spike 3 hook (padselect_s3.sh, PAD-1263) with
# stand-ins for the menu, mount and pkill: which tree it binds for each
# choice, that it becomes that tree's game (argv and exit code passed on), and
# that every failure boots img0.
#
# The stand-in mount cannot bind anything, so the hook's GAMES is a directory
# whose `game` is a link to $T/bound, and "binding" SRC re-points $T/bound at
# SRC/game: the hook's `exec $GAMES/game` then runs the bound tree's game.
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fails=0

mkdir -p "$T/games/pad" "$T/gamesdir"
for i in 0 1; do
    mkdir -p "$T/games/pad/img$i/t$i"
    cat > "$T/games/pad/img$i/t$i/game" <<EOF
#!/bin/sh
echo "GAME img$i \$*"
exit 7
EOF
    chmod +x "$T/games/pad/img$i/t$i/game"
    ln -s "t$i/game" "$T/games/pad/img$i/game"
done
ln -s "$T/bound" "$T/gamesdir/game"
conf_ok() { printf 'image=img0|A|a\nimage=img1|B|b\ndefault=0\ntimeout=0\n' > "$T/games/pad/images.conf"; }
conf_ok

# the menu: writes $CHOICE (when set) to --out, exits $MENU_RC
cat > "$T/sel" <<'EOF'
#!/bin/sh
case "$1" in --scores-save|--scores-load) echo "$*" >> "$SCOREARGS"; echo "[select] scores: fake ${1#--scores-}"; exit 0 ;; esac
while [ $# -gt 0 ]; do [ "$1" = --out ] && o=$2; shift; done
[ -n "${NETLOG:-}" ] && { sleep 1; echo menu >> "$NETLOG"; }
[ -n "$CHOICE" ] && echo "$CHOICE" > "$o"
exit ${MENU_RC:-0}
EOF
# mount: the last two arguments are SRC DST (--bind and -o bind alike)
cat > "$T/mount" <<EOF
#!/bin/sh
for a; do s=\$d; d=\$a; done
if [ -n "\$MOUNT_FAIL" ]; then case "\$s" in *"\$MOUNT_FAIL"*) exit 1 ;; esac; fi
echo "\$s" >> "$T/mounts"
# only a bind over the games directory changes the game; a store bind is logged
case "\$d" in */gamesdir) rm -f "$T/bound"; ln -s "\$s/game" "$T/bound" ;; *) echo "\$s \$d" >> "$T/storebinds" ;; esac
EOF
chmod +x "$T/sel" "$T/mount"

run() {  # run WANT LABEL [VAR=value ...]
    local want=$1 label=$2; shift 2
    rm -f "$T/mounts" "$T/out" "$T/bound" "$T/storebinds"
    out=$(env CHOICE= MOUNT_FAIL= PADSELECT_DIR="$T/games/pad" PADSELECT_GAMES="$T/gamesdir" \
        PADSELECT_BIN="$T/sel" PADSELECT_OUT="$T/out" PADSELECT_MOUNTCMD="$T/mount" \
        PADSELECT_PKILL=true PADSELECT_LOG= "$@" sh "$HERE/padselect_s3.sh" ARG 2>/dev/null)
    rc=$?
    if [ "$out" = "$want" ] && [ "$rc" = 7 ]; then
        echo "ok   $label"
    else
        echo "FAIL $label: rc=$rc out=[$out] want=[$want] mounts=[$(tr '\n' ' ' < "$T/mounts" 2>/dev/null)]"
        fails=$((fails + 1))
    fi
}

run "GAME img1 ARG" "choice 1 binds img1 and becomes its game" CHOICE=1
run "GAME img0 ARG" "choice 0 binds img0" CHOICE=0
run "GAME img0 ARG" "no choice boots img0" CHOICE=
run "GAME img0 ARG" "a choice past the list boots img0" CHOICE=5
run "GAME img0 ARG" "the bind of img1 refused boots img0" CHOICE=1 MOUNT_FAIL=img1
run "GAME img0 ARG" "no bind at all runs img0's game directly" CHOICE=1 MOUNT_FAIL=img
run "GAME img0 ARG" "no menu program boots img0" CHOICE=1 PADSELECT_BIN="$T/none"
run "GAME img1 ARG" "a menu that exits non-zero but chose is obeyed" CHOICE=1 MENU_RC=3
mv "$T/games/pad/images.conf" "$T/ic"
run "GAME img0 ARG" "no images.conf boots img0" CHOICE=1
printf 'image=../x|A|a\nimage=img1|B|b\n' > "$T/games/pad/images.conf"
run "GAME img0 ARG" "a directory name with a slash is refused" CHOICE=0
conf_ok
# PADSELECT_NOEXEC (the emulator's checkpointable run): bind, then stop - no game
noexec() {  # noexec WANT_RC WANT_MOUNT LABEL [VAR=value ...]
    local want_rc=$1 want_mount=$2 label=$3; shift 3
    rm -f "$T/mounts" "$T/out" "$T/bound"
    out=$(env CHOICE= MOUNT_FAIL= PADSELECT_NOEXEC=1 PADSELECT_DIR="$T/games/pad" PADSELECT_GAMES="$T/gamesdir" \
        PADSELECT_BIN="$T/sel" PADSELECT_OUT="$T/out" PADSELECT_MOUNTCMD="$T/mount" \
        PADSELECT_PKILL=true PADSELECT_LOG= "$@" sh "$HERE/padselect_s3.sh" 2>/dev/null)
    rc=$?
    got=$( [ -f "$T/mounts" ] && tr '\n' ' ' < "$T/mounts" | sed 's/ $//')
    if [ "$rc" = "$want_rc" ] && [ -z "$out" ] && [ "$got" = "$want_mount" ]; then
        echo "ok   $label"
    else
        echo "FAIL $label: rc=$rc out=[$out] mounts=[$got] want=[$want_mount]"
        fails=$((fails + 1))
    fi
}
noexec 0 "$T/games/pad/img1" "menu-only: choice 1 binds img1 and starts no game" CHOICE=1
noexec 3 "" "menu-only: no bind at all exits 3 for the caller" CHOICE=1 MOUNT_FAIL=img
# PAD-1309: padmenu.so beside the menu is copied out of /games/pad (the bind hides it)
# and goes FIRST in the game's LD_PRELOAD; the menu-only run leaves both alone
mkdir -p "$T/games/pad/img2/t2" "$T/run"
cat > "$T/games/pad/img2/t2/game" <<'EOF'
#!/bin/sh
echo "PRE ${LD_PRELOAD:-none}"
exit 7
EOF
chmod +x "$T/games/pad/img2/t2/game"
ln -s "t2/game" "$T/games/pad/img2/game"
printf 'image=img0|A|a\nimage=img1|B|b\nimage=img2|C|c\ndefault=0\ntimeout=0\n' > "$T/games/pad/images.conf"
echo "fake padmenu" > "$T/games/pad/padmenu.so"
run "PRE $T/run/padmenu.so:/x/shim.so" "padmenu.so first in the game's LD_PRELOAD" \
    CHOICE=2 PADSELECT_MENU_RUN="$T/run/padmenu.so" LD_PRELOAD=/x/shim.so
if cmp -s "$T/games/pad/padmenu.so" "$T/run/padmenu.so"; then echo "ok   padmenu.so copied out of /games/pad"
else echo "FAIL padmenu.so was not copied to the run directory"; fails=$((fails + 1)); fi
rm -f "$T/run/padmenu.so"
run "PRE none" "a menu-less build (no padmenu.so) preloads nothing" \
    CHOICE=2 PADSELECT_MENU_RUN="$T/run/padmenu.so" PADSELECT_MENU_SO="$T/none.so"
noexec 0 "$T/games/pad/img2" "menu-only: padmenu.so is the caller's to preload" \
    CHOICE=2 PADSELECT_MENU_RUN="$T/run/padmenu.so"
[ ! -e "$T/run/padmenu.so" ] || { echo "FAIL menu-only run copied padmenu.so"; fails=$((fails + 1)); }
rm -f "$T/games/pad/padmenu.so"
conf_ok
rm "$T/games/pad/img1/game"
run "GAME img0 ARG" "an image directory without a game boots img0" CHOICE=1
# ---- PAD-2088: high-score tables (hiscores=<N>|<group>) on the one shared store --------------
# img3 (stock, group shared) and img4 (a custom ruleset, group custom) are the same title, poke
for i in 3 4; do
    mkdir -p "$T/games/pad/img$i/poke"
    printf '#!/bin/sh\necho "GAME img%s $*"\nexit 7\n' "$i" > "$T/games/pad/img$i/poke/game"
    chmod +x "$T/games/pad/img$i/poke/game"
    ln -s "poke/game" "$T/games/pad/img$i/game"
done
NVT="$T/nv"; HST="$T/nvhs"; export SCOREARGS="$T/scoreargs"
mkdir -p "$NVT/poke"
hs_conf() { printf 'image=img3|Stock|a\nimage=img4|Custom|b\n%b' "$1" > "$T/games/pad/images.conf"; }
hs() {  # hs CHOICE WANT_CALLS WANT_LAST LABEL
    : > "$SCOREARGS"
    run "GAME img$(( $1 + 3 )) ARG" "$4: boots its image" CHOICE=$1 PADSELECT_NV="$NVT" PADSELECT_NV_HS="$HST"
    got=$(cat "$SCOREARGS"); last=$(cat "$HST/last.poke" 2>/dev/null)
    if [ "$got" = "$2" ] && [ "$last" = "$3" ]; then echo "ok   $4"
    else echo "FAIL $4: calls=[$got] want=[$2] last=[$last] want=[$3]"; fails=$((fails + 1)); fi
}
hs_conf 'hiscores=0|shared\nhiscores=1|custom\n'
hs 1 "--scores-save --store $NVT/poke --to $HST/shared/poke
--scores-load --from $HST/custom/poke --store $NVT/poke" "custom|$NVT/poke" \
    "the custom image booted first: the stock table saved as shared's, then custom's loaded"
hs 0 "--scores-save --store $NVT/poke --to $HST/custom/poke
--scores-load --from $HST/shared/poke --store $NVT/poke" "shared|$NVT/poke" \
    "the stock image next: custom's table saved, the stock table loaded back"
hs 0 "--scores-save --store $NVT/poke --to $HST/shared/poke" "shared|$NVT/poke" \
    "the stock image again: its table saved, nothing to load"
hs 1 "--scores-save --store $NVT/poke --to $HST/shared/poke
--scores-load --from $HST/custom/poke --store $NVT/poke" "custom|$NVT/poke" "the custom image again: its own table back"
hs_conf 'hiscores=1|../x\n'
hs 1 "" "custom|$NVT/poke" "a bad group name hands nothing over"
hs_conf ''
hs 1 "--scores-save --store $NVT/poke --to $HST/custom/poke
--scores-load --from $HST/shared/poke --store $NVT/poke" "" \
    "a card that splits nothing any more: the last table saved, the shared one put back"
hs 1 "" "" "a card that never split: nothing handed over"
rm -rf "$NVT/poke"
hs_conf 'hiscores=0|shared\nhiscores=1|custom\n'
hs 1 "" "custom|$NVT/poke" "no store yet (the game's first boot): nothing to hand over, the group remembered"
# a last file written before PAD-2148 names the group alone: its store was the shared one
mkdir -p "$NVT/poke"; echo custom > "$HST/last.poke"
hs 0 "--scores-save --store $NVT/poke --to $HST/custom/poke
--scores-load --from $HST/shared/poke --store $NVT/poke" "shared|$NVT/poke" \
    "an old group-only last file: saved from the shared store"
# ---- PAD-2148: own settings (scores=<N>|<name>): the image's own store bound over the title's --
NVO="$T/nvown"
own() {  # own CHOICE WANT_CALLS WANT_LAST WANT_STOREBINDS LABEL
    : > "$SCOREARGS"
    run "GAME img$(( $1 + 3 )) ARG" "$5: boots its image" CHOICE=$1 PADSELECT_NV="$NVT" \
        PADSELECT_NV_HS="$HST" PADSELECT_NV_OWN="$NVO"
    got=$(cat "$SCOREARGS"); last=$(cat "$HST/last.poke" 2>/dev/null)
    sb=$(cat "$T/storebinds" 2>/dev/null)
    if [ "$got" = "$2" ] && [ "$last" = "$3" ] && [ "$sb" = "$4" ]; then echo "ok   $5"
    else echo "FAIL $5: calls=[$got] want=[$2] last=[$last] want=[$3] binds=[$sb] want=[$4]"; fails=$((fails + 1)); fi
}
rm -rf "$HST" "$NVO"; echo settings > "$NVT/poke/NVM"
hs_conf 'scores=1|league\nhiscores=0|shared\nhiscores=1|league\n'
own 1 "--scores-save --store $NVT/poke --to $HST/shared/poke
--scores-load --from $HST/league/poke --store $NVO/league/poke" "league|$NVO/league/poke" \
    "$NVO/league/poke $NVT/poke" "an image with its own settings: its store made from the shared one and bound"
if [ "$(cat "$NVO/league/poke/NVM" 2>/dev/null)" = settings ]; then echo "ok   its store started as a copy of the shared one"
else echo "FAIL the own store was not copied from the shared one"; fails=$((fails + 1)); fi
own 0 "--scores-save --store $NVO/league/poke --to $HST/league/poke
--scores-load --from $HST/shared/poke --store $NVT/poke" "shared|$NVT/poke" "" \
    "the stock image next: the table saved from the own store, nothing bound"
echo other > "$NVT/poke/NVM"
own 1 "--scores-save --store $NVT/poke --to $HST/shared/poke
--scores-load --from $HST/league/poke --store $NVO/league/poke" "league|$NVO/league/poke" \
    "$NVO/league/poke $NVT/poke" "the own image again: the store it already has is bound"
if [ "$(cat "$NVO/league/poke/NVM")" = settings ]; then echo "ok   an existing own store is never copied over"
else echo "FAIL the own store was copied over"; fails=$((fails + 1)); fi
hs_conf 'scores=1|../x\n'
own 1 "--scores-save --store $NVO/league/poke --to $HST/league/poke
--scores-load --from $HST/shared/poke --store $NVT/poke" "" "" "a bad store name: the shared store"
conf_ok

# PAD-2147: the menu network - padnet started before the menu shows, stopped once it returns and before the game
cat > "$T/padnet" <<'EOF'
#!/bin/sh
echo "$1" >> "$NETLOG"
EOF
chmod +x "$T/padnet"
net() {  # net WANT_LOG LABEL [VAR=value ...]
    local want=$1 label=$2; shift 2
    rm -f "$T/netlog"
    run "GAME img0 ARG" "$label: boots the chosen game" CHOICE=0 NETLOG="$T/netlog" "$@"
    got=$(tr '\n' ' ' < "$T/netlog" 2>/dev/null)
    if [ "$got" = "$want" ]; then echo "ok   $label"; else
        echo "FAIL $label: log=[$got] want=[$want]"; fails=$((fails + 1)); fi
}
net "start menu stop " "padnet joins the Wi-Fi while the menu shows and leaves it before the game" \
    PADSELECT_PADNET="$T/padnet"
net "menu " "a card without padnet starts no network of its own" PADSELECT_PADNET="$T/none"

# PAD-2793: the log is on /data, so a boot can still be read after the power was cut
say() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi; }
D=$T/data2; mkdir -p "$D"
logged() {
    env CHOICE=0 MOUNT_FAIL= PADSELECT_DIR="$T/games/pad" PADSELECT_GAMES="$T/gamesdir" PADSELECT_BIN="$T/sel" \
        PADSELECT_OUT="$T/out" PADSELECT_MOUNTCMD="$T/mount" PADSELECT_PKILL=true PADSELECT_PADNET="$T/none" \
        PADSELECT_DATA="$D" sh "$HERE/padselect_s3.sh" >/dev/null 2>&1
}
echo 0123456789abcdef0123 > "$T/games/pad/menu.stamp"
logged
say "the log goes to /data and names the menu's sources" 'grep -q "menu built from sources 0123456789ab$" "$D/padselect.log"'
rm -f "$T/games/pad/menu.stamp"; rm -f "$D/padselect.log"
logged
say "a card without a stamp says so" 'grep -q "menu built from sources unknown$" "$D/padselect.log"'
head -c 300000 /dev/zero > "$D/padselect.log"
logged
say "a log that grew is put aside" '[ "$(wc -c < "$D/padselect.log")" -lt 5000 ] && [ "$(wc -c < "$D/padselect.log.1")" = 300000 ]'

if [ "$fails" = 0 ]; then echo "padselect_s3_test: OK"; else echo "padselect_s3_test: $fails failed"; exit 1; fi
