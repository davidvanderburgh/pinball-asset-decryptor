#!/bin/bash
# cardmodes.sh - EMULATING A CARD RUNS ITS OWN MODES (the item 149 family follow-up).
#
#   cardmodes.sh <card.raw>        called by run_game.sh before every boot; by hand it
#   cardmodes.sh ""                is safe too (it only ever touches $ROOT/lib/pad_mode.so
#                                  and the mode files in $ROOT/dump)
#
# ON A MACHINE a card that carries modes of our own loads them itself: the hook in its
# /etc/init.d/game_monitor (modehook.py) preloads /usr/local/padmode/mode.so into the game,
# and the object reads game.port and mode.cfg, mode1.cfg .. mode7.cfg beside it
# (mode_install.py lays them out on the rootfs partition, p2); a CODE mode compiled into the object
# has a <slug>.assets beside it instead (sdk/pad_mode_assets.h). THE RIG NEVER RUNS A CARD'S
# BOOT CHAIN - it execs ./game directly - so until this script a card with modes booted here
# with no runtime at all. And a mode's screen is authored VISIBLE and hidden by the runtime
# (plugins/stern/scene_write.py), so that boot showed every mode's panel over the HUD all
# game: a picture the machine never shows.
#
# So the rig asks the card, the way the boot selector asks it for its menu and its media
# (run_game.sh, parts.py --rootfs-dir: debugfs, no mount, no root): /usr/local/padmode is
# pulled out of the card's rootfs into a throwaway stage and put in the guest by
# modes/tryit.sh install - the ONE installer, the same one the Modes tab's Try it and the
# Emulate tab's override set use (object into $ROOT/lib, port and mode files into $ROOT/dump,
# each under a temporary name and renamed, after clearing what a previous run left). The card
# calls the object mode.so; the stage wants pad_mode.so, so it is renamed on the way.
#
# WHAT IT ANSWERS: the LAST LINE ON STDOUT is the guest path to preload (run_game.sh exports
# it as PAD_MODE_SO), or there is no stdout at all and the run is what it always was.
# Everything said to a human goes to stderr as "[modes] ...", which lands in the run's log;
# watch.sh republishes those lines on its own stdout, which is what the Emulate tab shows.
#
# THE RULES
#   * PAD_MODE_SO ALREADY SET WINS. The project's override set (Emulate tab, item 149), the
#     Modes tab's Try it and a run scripted by hand all name their own runtime and have put
#     their own files in the guest. The card's modes are left out, one line says so, and
#     NOTHING in the guest is touched.
#   * PAD_CARD_MODES=0 opts out: the card is not asked at all.
#   * A CARD WITHOUT /usr/local/padmode IS TODAY'S RUN: no output, no files, no line.
#   * A card whose game_monitor does not load the object would not run its modes on a
#     machine either, so it does not here: emulating a card means what booting it means.
#   * A MULTI-BOOT CARD HAS ONE ROOTFS, the primary's, so its /usr/local/padmode is image 0's
#     set. Since PAD-226 the build carries every OTHER image's set to
#     /usr/local/codeselect/modes/img<N>/ and the machine's select.sh binds the booted image's
#     set (or modes/none) over /usr/local/padmode. PAD_CARD_IMAGE=<N> asks for that image the
#     same way: run_game.sh asks again once its menu has chosen image N. On a card with a
#     modes/ directory an image with no img<N> runs NO modes (not the primary's); a card
#     built before per-image modes has no such directory and every image gets the primary's
#     set, exactly as that card behaves on a machine.
#   * NOTHING LEAKS INTO A LATER RUN. An install of ours leaves a marker beside the files
#     ($ROOT/dump/cardmodes.from). A later run that installs nothing - a stock card, an
#     extracted title, the opt-out - finds the marker and takes those files out again.
#     tryit.sh install removes the marker with the files it replaces, so the marker only
#     ever describes files this script put there. No marker: nothing is removed, ever.
#   * IT NEVER STOPS A RUN. The card asked for this, nobody typed it (the boot selector's
#     rule, run_game.sh): a card that cannot be read, or a guest this account cannot write
#     to, is a line in the log and the boot the rig has always done.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$HERE/../padpath.sh"
CARD=${1:-}
IMAGE=${PAD_CARD_IMAGE:-0}
case "$IMAGE" in ''|*[!0-9]*) IMAGE=0 ;; esac
MODES_DIR=/usr/local/codeselect/modes     # PAD-226: images 1..N's own sets on a multi-boot card
DUMP=$ROOT/dump
MARK=$DUMP/cardmodes.from
CARD_DIR=/usr/local/padmode
HOOK="LD_PRELOAD=$CARD_DIR/mode.so"
OBJECT=/lib/pad_mode.so                 # where tryit.sh install puts it, as the guest sees it

say() { echo "[modes] $*" >&2; }

# What an earlier install OF OURS left, taken out again - and only that (see the marker rule).
forget() {
    [ -f "$MARK" ] || return 0
    rm -f "$DUMP"/mode.cfg "$DUMP"/mode[1-7].cfg "$DUMP/game.port" \
          "$DUMP"/mode.start "$DUMP"/mode[1-7].start "$DUMP/mode.stop" "$DUMP/mode.clip" \
          "$DUMP/mode.log" "$DUMP"/*.assets "$DUMP"/*.padgfx "$DUMP/stock.cfg" "$DUMP/clips.cfg" "$DUMP/sounds.cfg" "$DUMP/picture.cfg" "$DUMP/settings.cfg" "$DUMP/attract.cfg" "$DUMP/coop.cfg" "$DUMP/idle.cfg" "$DUMP/wifiqr.cfg" "$DUMP/icnotice.cfg" "$DUMP/playtimes.cfg" "$DUMP/handicap.cfg" "$DUMP/access.cfg" "$DUMP/captions.cfg" "$DUMP/comp.cfg" "$DUMP/cabshow.cfg" "$DUMP"/cabrec[0-7].bin "$DUMP/addcab.cfg" "$DUMP/scorefeed.cfg" "$DUMP/speaker.cfg" "$DUMP/speaker.sh" "$DUMP/shairport-sync" "$DUMP/dlna-speaker" "$DUMP/records.cfg" "$DUMP/saved.cfg" "$DUMP/videomodes.cfg" "$DUMP/battleidle.cfg" "$DUMP"/battle[amrcpths]*.cfg "$DUMP/buttons.cfg" "$DUMP/startmenu.cfg" "$DUMP/padmenu.cfg" "$DUMP/history.cfg" "$DUMP/quiet.cfg" "$DUMP/race.cfg" "$DUMP/duel.cfg" "$DUMP/timedgame.cfg" "$DUMP/modeselect.cfg" "$DUMP/scenes.cfg" "$DUMP"/scn_*.radium "$MARK" 2>/dev/null
    return 0
}

# "name   ATOMIC BREATH" -> ATOMIC BREATH, one per mode file, in slot order, then one per code
# mode's <slug>.assets (in slug order), comma separated.
names_of() {   # names_of <dir>
    local f n out=""
    for f in "$1"/mode.cfg "$1"/mode[1-7].cfg "$1"/*.assets; do
        [ -f "$f" ] || continue
        n=$(tr -d '\r' < "$f" | awk '$1 == "name" { $1 = ""; sub(/^[ \t]+/, ""); print; exit }')
        [ -n "$n" ] || n=$(basename "$f")
        out="${out:+$out, }$n"
    done
    echo "$out"
}
count_of() {   # count_of <dir>
    local f n=0
    for f in "$1"/mode.cfg "$1"/mode[1-7].cfg "$1"/*.assets; do [ -f "$f" ] && n=$((n + 1)); done
    echo "$n"
}

if [ "${PAD_CARD_MODES:-1}" = 0 ]; then
    [ -n "${PAD_MODE_SO:-}" ] || forget
    [ -n "$CARD" ] && say "PAD_CARD_MODES=0: the card is not asked for modes of its own"
    exit 0
fi
if [ -z "$CARD" ] || [ ! -f "$CARD" ]; then
    [ -n "${PAD_MODE_SO:-}" ] || forget
    exit 0
fi

STAGE=$(mktemp -d "${TMPDIR:-/tmp}/padcardmodes.XXXXXX" 2>/dev/null) || {
    say "no temporary folder to read the card's modes into: this run boots without them"
    exit 0
}
trap 'rm -rf "$STAGE"' EXIT

# Absent is not an error and says nothing: parts.py prints the folder it made, or nothing.
WHO="this card"
S=""
if [ "$IMAGE" != 0 ]; then
    # IMAGE N OF A MULTI-BOOT CARD (PAD-226): its own set, when the card keeps per-image sets
    python3 "$RIG/parts.py" --rootfs-dir "$MODES_DIR" "$STAGE" "$CARD" >/dev/null 2>&1
    if [ -d "$STAGE/modes" ]; then
        if [ ! -f "$STAGE/modes/img$IMAGE/mode.so" ]; then
            [ -n "${PAD_MODE_SO:-}" ] || forget
            say "image $IMAGE of this card runs no custom modes of its own (the primary's stay with the primary)"
            exit 0
        fi
        S=$STAGE/modes/img$IMAGE
        WHO="image $IMAGE of this card"
    fi
fi
if [ -z "$S" ]; then
    python3 "$RIG/parts.py" --rootfs-dir "$CARD_DIR" "$STAGE" "$CARD" >/dev/null 2>&1
    S=$STAGE/padmode
fi
if [ ! -f "$S/mode.so" ]; then
    [ -n "${PAD_MODE_SO:-}" ] || forget
    exit 0
fi
N=$(count_of "$S")
NAMES=$(names_of "$S")
WHAT="$N mode(s) of its own${NAMES:+ ($NAMES)}"
# PAD-446: clips.cfg (clips that play one of several at random) is a reason of its own to run
# the object: a card whose only change of that kind is its random clips has no mode file
CLIPS=0
[ -f "$S/clips.cfg" ] && CLIPS=$(grep -c "^clip	" "$S/clips.cfg" 2>/dev/null)
case "$CLIPS" in ''|*[!0-9]*) CLIPS=0 ;; esac
if [ "$CLIPS" != 0 ]; then
    if [ "$N" = 0 ]; then WHAT="$CLIPS clip(s) that play one of several at random"
    else WHAT="$WHAT and $CLIPS clip(s) that play one of several at random"; fi
fi
# PAD-494: sounds.cfg (the music modes) is a reason of its own too. PAD-1889: every line the runtime acts on
# counts, not only `sound` lines - a card whose music modes' files all went into sound banks has `bsid` lines and
# no `sound` line (and a jukebox's, a shot's or an attract sound's lines are theirs), and the runtime plays those
# (sndm_read); counting `sound` alone booted such a card here with no runtime at all, every mode playing mode 1's
SOUNDS=0
[ -f "$S/sounds.cfg" ] && SOUNDS=$(tr -d '\r' < "$S/sounds.cfg" \
    | awk '$1 != "" && $1 !~ /^#/ && $1 != "only" && $1 != "setting" && $1 != "force" && $1 != "profile" && $1 != "pforce" { n++ } END { print n + 0 }')
case "$SOUNDS" in ''|*[!0-9]*) SOUNDS=0 ;; esac
if [ "$SOUNDS" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ]; then WHAT="music modes ($SOUNDS sound id(s))"
    else WHAT="$WHAT and music modes ($SOUNDS sound id(s))"; fi
fi
# PAD-537: picture.cfg (the picture settings) is a reason of its own too
PICTURE=0
[ -f "$S/picture.cfg" ] && PICTURE=$(grep -c "^setting	" "$S/picture.cfg" 2>/dev/null)
case "$PICTURE" in ''|*[!0-9]*) PICTURE=0 ;; esac
if [ "$PICTURE" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ]; then WHAT="picture settings ($PICTURE)"
    else WHAT="$WHAT and picture settings ($PICTURE)"; fi
fi
# PAD-782: attract.cfg (the owner's attract items) is a reason of its own too
ATTRACT=0
[ -f "$S/attract.cfg" ] && ATTRACT=$(grep -c "^item \|^code_item \|^champions off" "$S/attract.cfg" 2>/dev/null)
case "$ATTRACT" in ''|*[!0-9]*) ATTRACT=0 ;; esac
if [ "$ATTRACT" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ]; then WHAT="attract items ($ATTRACT)"
    else WHAT="$WHAT and attract items ($ATTRACT)"; fi
fi
# PAD-1017: coop.cfg (co-op play) is a reason of its own too
COOP=0
[ -f "$S/coop.cfg" ] && COOP=$(grep -c "^coop on" "$S/coop.cfg" 2>/dev/null)
case "$COOP" in ''|*[!0-9]*) COOP=0 ;; esac
if [ "$COOP" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ]; then WHAT="co-op play"
    else WHAT="$WHAT and co-op play"; fi
fi
# PAD-1022: idle.cfg (inactivity pausing the game's timers) is a reason of its own too
IDLE=0
[ -f "$S/idle.cfg" ] && IDLE=$(grep -c "^idle on" "$S/idle.cfg" 2>/dev/null)
case "$IDLE" in ''|*[!0-9]*) IDLE=0 ;; esac
if [ "$IDLE" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ]; then WHAT="inactivity pausing the timers"
    else WHAT="$WHAT and inactivity pausing the timers"; fi
fi
# PAD-1894: wifiqr.cfg (phone Wi-Fi QR codes) is a reason of its own too
WQR=0
[ -f "$S/wifiqr.cfg" ] && WQR=$(grep -c "^wifiqr on" "$S/wifiqr.cfg" 2>/dev/null)
case "$WQR" in ''|*[!0-9]*) WQR=0 ;; esac
if [ "$WQR" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ]; then WHAT="phone Wi-Fi QR codes"
    else WHAT="$WHAT and phone Wi-Fi QR codes"; fi
fi
# PAD-1033: handicap.cfg (a handicap for each player) is a reason of its own too
HAND=0
[ -f "$S/handicap.cfg" ] && HAND=$(grep -c "^handicap on" "$S/handicap.cfg" 2>/dev/null)
case "$HAND" in ''|*[!0-9]*) HAND=0 ;; esac
if [ "$HAND" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ]; then WHAT="handicaps"
    else WHAT="$WHAT and handicaps"; fi
fi
# PAD-1040: cabshow.cfg (the card's expression light shows) is a reason of its own too
CABS=0
[ -f "$S/cabshow.cfg" ] && CABS=$(grep -c "^show " "$S/cabshow.cfg" 2>/dev/null)
case "$CABS" in ''|*[!0-9]*) CABS=0 ;; esac
if [ "$CABS" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ]; then WHAT="expression light shows"
    else WHAT="$WHAT and expression light shows"; fi
fi
# PAD-1041: comp.cfg (Prolonged Competition on the start menu) is a reason of its own too
COMP=0
[ -f "$S/comp.cfg" ] && COMP=$(grep -c "^comp on" "$S/comp.cfg" 2>/dev/null)
case "$COMP" in ''|*[!0-9]*) COMP=0 ;; esac
if [ "$COMP" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ]; then WHAT="prolonged competition"
    else WHAT="$WHAT and prolonged competition"; fi
fi
# PAD-1204: scorefeed.cfg (each game's final scores posted to the owner's server) is a reason of its own too
FEED=0
[ -f "$S/scorefeed.cfg" ] && FEED=$(grep -c "^feed " "$S/scorefeed.cfg" 2>/dev/null)
case "$FEED" in ''|*[!0-9]*) FEED=0 ;; esac
if [ "$FEED" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ]; then WHAT="the score feed"
    else WHAT="$WHAT and the score feed"; fi
fi
# PAD-1280: records.cfg (the owner's records on the game's high scores) is a reason of its own too
REC=0
[ -f "$S/records.cfg" ] && REC=$(grep -c "^rec " "$S/records.cfg" 2>/dev/null)
case "$REC" in ''|*[!0-9]*) REC=0 ;; esac
if [ "$REC" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ]; then WHAT="records on the high scores"
    else WHAT="$WHAT and records on the high scores"; fi
fi
# Image sets (PAD-1390; Simon 2026-11-18: a card whose only runtime feature was its image sets booted without the
# runtime, so the operator's IMAGE SET changed nothing in the emulator): scenes.cfg is a reason of its own too
SCENES=0
[ -f "$S/scenes.cfg" ] && SCENES=$(grep -c "^scene	" "$S/scenes.cfg" 2>/dev/null)
case "$SCENES" in ''|*[!0-9]*) SCENES=0 ;; esac
if [ "$SCENES" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ]; then WHAT="image sets ($SCENES scene file(s))"
    else WHAT="$WHAT and image sets ($SCENES scene file(s))"; fi
fi
# PAD-1589: access.cfg (colour-blind insert colours, spoken scores, captions) is a reason of its own too
ACC=0
[ -f "$S/access.cfg" ] && ACC=$(grep -c -E "^(cvd|colors|spoken|captions)	" "$S/access.cfg" 2>/dev/null)
case "$ACC" in ''|*[!0-9]*) ACC=0 ;; esac
if [ "$ACC" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ]; then WHAT="accessibility"
    else WHAT="$WHAT and accessibility"; fi
fi

# BOOT MENU FLIPPER (2026-11-25): padmenu.cfg (where the service menu row's value is, for padmenu.so) is a reason of
# its own too - a card whose only change is that row has nothing else beside the object
FLIPROW=0
[ -f "$S/padmenu.cfg" ] && FLIPROW=$(grep -c "^flip_secs	" "$S/padmenu.cfg" 2>/dev/null)
case "$FLIPROW" in ''|*[!0-9]*) FLIPROW=0 ;; esac
if [ "$FLIPROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ]; then WHAT="the BOOT MENU FLIPPER row"
    else WHAT="$WHAT and the BOOT MENU FLIPPER row"; fi
fi
# PAD-1790: history.cfg (where the service menu's GAME HISTORY row keeps its value, for the runtime) is one too
HISTROW=0
[ -f "$S/history.cfg" ] && HISTROW=$(grep -c "^row	" "$S/history.cfg" 2>/dev/null)
case "$HISTROW" in ''|*[!0-9]*) HISTROW=0 ;; esac
if [ "$HISTROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ]; then WHAT="the GAME HISTORY row"
    else WHAT="$WHAT and the GAME HISTORY row"; fi
fi
# PAD-2004: modeselect.cfg (the service menu's MODE SELECT row and the game's modes for the start menu) is one too
MSELROW=0
[ -f "$S/modeselect.cfg" ] && MSELROW=$(grep -c "^row	" "$S/modeselect.cfg" 2>/dev/null)
case "$MSELROW" in ''|*[!0-9]*) MSELROW=0 ;; esac
if [ "$MSELROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ]; then WHAT="the MODE SELECT row"
    else WHAT="$WHAT and the MODE SELECT row"; fi
fi
# Simon (2026-12-14): startmenu.cfg (the start menu's countdown, caption swap and ends) is one too
SMENU=0
[ -f "$S/startmenu.cfg" ] && SMENU=$(grep -c . "$S/startmenu.cfg" 2>/dev/null)
case "$SMENU" in ''|*[!0-9]*) SMENU=0 ;; esac
if [ "$SMENU" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ]; then WHAT="the start menu settings"
    else WHAT="$WHAT and the start menu settings"; fi
fi
# Simon (2026-12-09): settings.cfg (the service menu's own settings: sub-pages, MORE SETTINGS, stand-in rows) is one
# too - a fresh project's Write carries the Example layout's stand-in rows and nothing else
SETROWS=0
[ -f "$S/settings.cfg" ] && SETROWS=$(grep -c "^option	" "$S/settings.cfg" 2>/dev/null)
case "$SETROWS" in ''|*[!0-9]*) SETROWS=0 ;; esac
if [ "$SETROWS" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SMENU" = 0 ]; then WHAT="the service menu settings"
    else WHAT="$WHAT and the service menu settings"; fi
fi
# PAD-2389: icnotice.cfg (the power-up notice that Insider Connected is off) alone is a card of Offline Insider
ICN=0
[ -f "$S/icnotice.cfg" ] && ICN=$(grep -c "^gfx " "$S/icnotice.cfg" 2>/dev/null)
case "$ICN" in ''|*[!0-9]*) ICN=0 ;; esac
if [ "$ICN" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ]; then WHAT="Offline Insider's power-up notice"
    else WHAT="$WHAT and the power-up notice"; fi
fi
# PAD-2339: quiet.cfg (the service menu's QUIET HOURS row, its times and its level) alone is a card of quiet hours
QUIETROW=0
[ -f "$S/quiet.cfg" ] && QUIETROW=$(grep -c "^row	" "$S/quiet.cfg" 2>/dev/null)
case "$QUIETROW" in ''|*[!0-9]*) QUIETROW=0 ;; esac
if [ "$QUIETROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ]; then WHAT="the QUIET HOURS row"
    else WHAT="$WHAT and the QUIET HOURS row"; fi
fi
# PAD-2470: playtimes.cfg (the PLAY TIMES row, its times and its PIN) alone is a card of play times
PLAYROW=0
[ -f "$S/playtimes.cfg" ] && PLAYROW=$(grep -c "^row	" "$S/playtimes.cfg" 2>/dev/null)
case "$PLAYROW" in ''|*[!0-9]*) PLAYROW=0 ;; esac
if [ "$PLAYROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ] && [ "$QUIETROW" = 0 ]; then WHAT="the PLAY TIMES row"
    else WHAT="$WHAT and the PLAY TIMES row"; fi
fi
# PAD-2461: race.cfg (the service menu's RACE YOUR BEST row) alone is a card of the race against the best game
RACEROW=0
[ -f "$S/race.cfg" ] && RACEROW=$(grep -c "^row " "$S/race.cfg" 2>/dev/null)
case "$RACEROW" in ''|*[!0-9]*) RACEROW=0 ;; esac
if [ "$RACEROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ] && [ "$QUIETROW" = 0 ] && [ "$PLAYROW" = 0 ]; then WHAT="the RACE YOUR BEST row"
    else WHAT="$WHAT and the RACE YOUR BEST row"; fi
fi
# PAD-2600: duel.cfg (the service menu's DUEL row) alone is a card of the duel
DUELROW=0
[ -f "$S/duel.cfg" ] && DUELROW=$(grep -c "^row " "$S/duel.cfg" 2>/dev/null)
case "$DUELROW" in ''|*[!0-9]*) DUELROW=0 ;; esac
if [ "$DUELROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ] && [ "$QUIETROW" = 0 ] && [ "$PLAYROW" = 0 ] && [ "$RACEROW" = 0 ]; then WHAT="the DUEL row"
    else WHAT="$WHAT and the DUEL row"; fi
fi
# PAD-2778: timedgame.cfg (the service menu's TIMED GAME row) alone is a card of the timed game
TIMEDROW=0
[ -f "$S/timedgame.cfg" ] && TIMEDROW=$(grep -c "^row " "$S/timedgame.cfg" 2>/dev/null)
case "$TIMEDROW" in ''|*[!0-9]*) TIMEDROW=0 ;; esac
if [ "$TIMEDROW" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ] && [ "$QUIETROW" = 0 ] && [ "$PLAYROW" = 0 ] && [ "$RACEROW" = 0 ] && [ "$DUELROW" = 0 ]; then WHAT="the TIMED GAME row"
    else WHAT="$WHAT and the TIMED GAME row"; fi
fi
# PAD-2714: speaker.cfg (the machine as a speaker while no game is on) alone is a card of the speaker
SPEAK=0
[ -f "$S/speaker.cfg" ] && SPEAK=$(grep -c "^fifo " "$S/speaker.cfg" 2>/dev/null)
case "$SPEAK" in ''|*[!0-9]*) SPEAK=0 ;; esac
if [ "$SPEAK" != 0 ]; then
    if [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ] && [ "$QUIETROW" = 0 ] && [ "$PLAYROW" = 0 ] && [ "$RACEROW" = 0 ] && [ "$DUELROW" = 0 ] && [ "$TIMEDROW" = 0 ]; then WHAT="the speaker"
    else WHAT="$WHAT and the speaker"; fi
fi


# PAD-1552: THREE forms of the hook load the runtime (modehook.py BLOCKS). A single card's names the object
# on its LD_PRELOAD line ($HOOK); a multi-boot card's (PAD-1309) and a remote-buttons card's (PAD-1467)
# gather what is there into PADPRE and preload that. Looking for the first form alone, every multi-boot
# card booted here without its modes ("a machine would not run them either") while a machine ran them.
MONITOR=$(python3 "$RIG/parts.py" --rootfs-file /etc/init.d/game_monitor "$CARD" 2>/dev/null)
hooked() {
    printf '%s\n' "$MONITOR" | grep -qF "$HOOK" && return 0
    printf '%s\n' "$MONITOR" | grep -qF "PADPRE=\${PADPRE:+\$PADPRE:}$CARD_DIR/mode.so" \
        && printf '%s\n' "$MONITOR" | grep -qF 'LD_PRELOAD=$PADPRE $1'
}
if ! hooked; then
    [ -n "${PAD_MODE_SO:-}" ] || forget
    say "$WHO holds $WHAT, but the card's game_monitor does not load them:"
    say "  a machine would not run them either, so this run does not"
    exit 0
fi
if [ -n "${PAD_MODE_SO:-}" ]; then
    say "$WHO carries $WHAT, and this run brings a mode runtime of its own" \
        "(PAD_MODE_SO=$PAD_MODE_SO): that one runs, the card's own modes are left out"
    exit 0
fi
if [ ! -f "$S/game.port" ] || { [ "$N" = 0 ] && [ "$CLIPS" = 0 ] && [ "$SOUNDS" = 0 ] && [ "$PICTURE" = 0 ] && [ "$ATTRACT" = 0 ] && [ "$COOP" = 0 ] && [ "$IDLE" = 0 ] && [ "$WQR" = 0 ] && [ "$HAND" = 0 ] && [ "$CABS" = 0 ] && [ "$COMP" = 0 ] && [ "$FEED" = 0 ] && [ "$REC" = 0 ] && [ "$SCENES" = 0 ] && [ "$QUIETROW" = 0 ] && [ "$PLAYROW" = 0 ] && [ "$RACEROW" = 0 ] && [ "$DUELROW" = 0 ] && [ "$TIMEDROW" = 0 ] && [ "$SPEAK" = 0 ] && [ "$ACC" = 0 ] && [ "$FLIPROW" = 0 ] && [ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ]; }; then
    forget
    say "$WHO carries a mode object but no $([ -f "$S/game.port" ] && echo "mode file" || echo "port file") beside it:"
    say "  nothing the emulator can run. This run boots without it"
    exit 0
fi

mv "$S/mode.so" "$S/pad_mode.so"
if ! said=$(bash "$HERE/tryit.sh" install "$S" 2>&1); then
    forget
    say "$WHO carries $WHAT, and they could NOT be put in the emulator:"
    printf '%s\n' "$said" | sed 's/^/[modes]   /' >&2
    say "  this run boots WITHOUT them (their screens may sit over the game's own)"
    exit 0
fi
{ echo "card=$CARD"; echo "image=$IMAGE"; echo "modes=$N"; } > "$MARK" 2>/dev/null
# ROOT IS ELEVATION, NOT OWNERSHIP (padpath.sh): the app's Start is a root launch carrying the
# desktop user's rig, and what it installs goes back to that user so a later Try it of theirs
# can replace it. A failure here costs nothing: tryit.sh removes by directory, not by owner.
if [ "$(id -u)" = 0 ]; then
    _o=$(stat -c %U "$PAD_HOME" 2>/dev/null)
    [ -n "$_o" ] && [ "$_o" != root ] && chown "$_o" "$ROOT$OBJECT" "$DUMP/game.port" \
        "$DUMP"/mode.cfg "$DUMP"/mode[1-7].cfg "$DUMP"/*.assets "$DUMP"/*.padgfx "$DUMP"/stock.cfg "$DUMP"/clips.cfg "$DUMP"/sounds.cfg "$DUMP"/picture.cfg "$DUMP"/settings.cfg "$DUMP"/attract.cfg "$DUMP"/coop.cfg "$DUMP"/idle.cfg "$DUMP"/icnotice.cfg "$DUMP"/playtimes.cfg "$DUMP"/handicap.cfg "$DUMP"/access.cfg "$DUMP"/captions.cfg "$DUMP"/comp.cfg "$DUMP"/cabshow.cfg "$DUMP"/cabrec[0-7].bin "$DUMP"/addcab.cfg "$DUMP"/scorefeed.cfg "$DUMP"/speaker.cfg "$DUMP"/speaker.sh "$DUMP"/shairport-sync "$DUMP"/dlna-speaker "$DUMP"/records.cfg "$DUMP"/saved.cfg "$DUMP"/videomodes.cfg "$DUMP"/battleidle.cfg "$DUMP"/battle[amrcpths]*.cfg "$DUMP"/buttons.cfg "$DUMP"/startmenu.cfg "$DUMP"/padmenu.cfg "$DUMP"/history.cfg "$DUMP"/quiet.cfg "$DUMP"/race.cfg "$DUMP"/duel.cfg "$DUMP"/timedgame.cfg "$DUMP"/modeselect.cfg "$DUMP"/scenes.cfg "$DUMP"/scn_*.radium "$MARK" 2>/dev/null
fi
say "$WHO carries $WHAT: their runtime runs in this game, as on the machine"
echo "$OBJECT"
