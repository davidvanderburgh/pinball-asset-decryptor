#!/bin/sh
# Power-up of a multi-boot card (PAD): the menu, then the version chosen in it.
#
#   /home/debian/<game>            the first version, as it always was
#   /home/debian/pad_boot/<v>      another version, whole
#   /home/debian/pad_boot/nv/owner the version the settings chip belongs to
#
# The menu is the first version's own program with pad_boot.so in it. It hands the settings chip over and ends, and
# the version the chip belongs to is the one started here: whatever goes wrong before that, a game starts with its own
# settings. Another version is laid over the first one's folder, so its own service.sh and every path in it are right.
BOOT=$(cd "$(dirname "$0")" && pwd)
GAME=$(cat "$BOOT/game")
FIRST=$(cat "$BOOT/first")
HOME_PATH=$(dirname "$BOOT")/$GAME

menu_run() {
    cd "$HOME_PATH" || return
    ./gpio.sh
    ./spi.sh
    LD_LIBRARY_PATH="./lib:$LD_LIBRARY_PATH" LD_PRELOAD="$BOOT/pad_boot.so" nice -n -20 "./$GAME"
}
play() { exec "$HOME_PATH/service.sh"; }
# PAD's emulator starts the programs its own way
[ -n "$PAD_BOOT_RIG" ] && . "$PAD_BOOT_RIG"

export PAD_BOOT="$BOOT"
menu_run
[ -f "$BOOT/nv/journal" ] && PAD_BOOT_FINISH=1 menu_run
unset PAD_BOOT

V=$(cat "$BOOT/nv/owner" 2>/dev/null)
if [ -n "$V" ] && [ "$V" != "$FIRST" ] && [ -f "$BOOT/$V/$GAME" ]; then
    mount --bind "$BOOT/$V" "$HOME_PATH"
fi
cd /
play
