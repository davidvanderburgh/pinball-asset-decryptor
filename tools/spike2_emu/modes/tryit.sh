#!/bin/bash
# tryit.sh - the rig side of the Modes tab's Try it (item 127).
#
#   tryit.sh check                 BEFORE the app builds anything: the same ownership test
#                                  install runs, and nothing else. Exit 0 and "the rig is
#                                  ready for the modes", or exit 1 with install's sentence.
#                                  A build is minutes; this is a second, so it goes first
#   tryit.sh install <stage dir>   before the run: <stage>/pad_mode.so -> $ROOT/lib/pad_mode.so
#                                  (PAD_MODE_SO=/lib/pad_mode.so), <stage>/game.port ->
#                                  $ROOT/dump/game.port, <stage>/gamecheck.on (Check this game,
#                                  gamecheck.sh) and <stage>/soundlog.only (PAD-1071) -> $ROOT/dump, <stage>/mode*.cfg (and stock/clips/sounds/picture/attract/coop/idle/wifiqr/handicap/comp/cabshow/addcab/scorefeed/records/saved/buttons.cfg) and each code mode's
#                                  <stage>/<slug>.assets (sdk/pad_mode_assets.h) -> $ROOT/dump,
#                                  after clearing the mode files, triggers and mode.log a
#                                  previous run left there. cardmodes.sh calls this too, for
#                                  the modes a CARD carries (run_game.sh, every card boot)
#   tryit.sh start [K]             start slot K now: touch $ROOT/dump/mode.start (K = 0) or
#                                  modeK.start - the runtime starts it when a game is in play
#   tryit.sh start-code <name>     start the CODE mode named now: touch $ROOT/dump/<name>.start
#                                  (its folder name, [a-z0-9_] only, the rule stop uses)
#   tryit.sh stop [NAME...]        end the running mode: touch $ROOT/dump/mode.stop, and
#                                  NAME.stop for each CODE mode named (its folder name,
#                                  [a-z0-9_] only: a code mode reads only its own trigger)
#   tryit.sh push <file> <K>       an edited mode file in as slot K while the game runs; the
#                                  runtime re-reads its files twice a second (hot reload)
#   tryit.sh live <so> <slug> <n>  PAD-2704: one blocks mode compiled again (build_mode.sh -s) into the running game,
#                                  serial <n>. Waits up to 8 s for the runtime's answer and prints it: "@@live ok",
#                                  "@@live wait" (it goes in when the mode's run is over) or "@@live no <why>".
#                                  "@@busy" and exit 4 while the boot is being saved or loaded
#   tryit.sh liveready             can the running game take one now? "@@busy" and exit 4 while it cannot
#   tryit.sh livesaid <slug> <n>   what became of that one since, the same way, without waiting
#   tryit.sh startmode <route> <n> PAD-1988, the Emulate tab's Start a mode: the game's OWN mode n started now by its
#                                  own start ($ROOT/dump/startmode.go; route rule, wizard, go, block or gmode - the port row
#                                  that names it). Only a run with startmode.on (soundlog.sh) answers; it waits for a
#                                  game in play and says what happened in mode.log ("start a mode: ...")
#   tryit.sh startmode sound <request> [<key>]
#   tryit.sh startmode clip <name> PAD-2289, See it in the game: one of the game's sounds (the recording with that record
#                                  key, 16 hex digits, when one is given) or clips played now, over the game in play
#   tryit.sh game                  PAD-1669: put a game in play (a coin, Start, the ball plunged: plunge.py game)
#   tryit.sh replay <name> <inputs> <seed> <level> <offset> [STEP...]
#                                  PAD-1669: the video mode <name> plays a recording when it next starts:
#                                  <inputs> (one byte a step) to $DUMP/<name>.inputs, its seed, level and sound
#                                  offset (ms; the player's calibration, which a rhythm phase steps by) to
#                                  <name>.replay, the steps it holds at (the match check's frames) to <name>.holds
#   tryit.sh noreplay <name>       that recording taken back (its next start is played on the buttons)
#   tryit.sh go <name>             a video mode held at a step goes on (<name>.go)
#   tryit.sh watch                 PAD-2338: which blocks of the run's modes run, one JSON line a change; pause, step <slug>
#                                  and resume on stdin (blkwatch.py). It ends when stdin does
#   tryit.sh bot                   PAD-2554: the bot's hands: flies the ball where stdin says (modebot.py) until stdin ends
#   tryit.sh shot <png>            the machine's screen now, as a PNG (glshot.sh: the guest's own framebuffer)
#   tryit.sh modelog [BYTES]       the runtime's log of this run (mode.log), from byte BYTES on, after a first line
#                                  "@@modelog SIZE" (the file's size: where the next read starts; what WSL itself
#                                  prints around a command must not move it)
#   tryit.sh armed                 did the runtime hook the running game? Reads nothing but
#                                  $ROOT/dump/mode.log (install clears it, so it is this
#                                  run's): its "armed:" line and exit 0, its "NOT THIS
#                                  GAME'S PORT" line and exit 3, or nothing yet and exit 2
#
# WHERE THE GUEST'S / IS, ASKED OF padpath.sh, which knows whose rig this is (a root
# launch's $HOME is /root, where no rig lives). Every copy lands under a temporary name
# and is renamed into place, so the running game never reads half a file - and a
# replaced object is a new inode, never one rewritten under a game that has it mapped.
# The temporary name is unique PER CALL: two pushes of one slot at once (the tab's
# hot reload and a Try it install can overlap) must not copy over each other's
# half-written file, and whichever renames last is the one the game reads.
# Paths come in as arguments, never through a shell string: wsl.exe re-parses its
# command line and a $ in it would expand on the wrong side.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$HERE/../padpath.sh"
DUMP=$ROOT/dump
LIB=$ROOT/lib

die() { echo "[tryit] $*" >&2; exit 1; }
put() {   # put <src> <dest>
    # $$ tells two scripts apart; $RANDOM tells two puts of one script apart, and
    # keeps a re-used pid (a script that ends and another that starts) from
    # meeting a temp file the first left behind after a kill.
    local t="$2.tryit.$$.$RANDOM.tmp"
    cp "$1" "$t" && mv -f "$t" "$2" || { rm -f "$t"; return 1; }
}
warming() {   # is the boot being saved, or a saved one loaded?
    local warm
    warm=$(cat "$PAD_LOGDIR/padwarm.pid" 2>/dev/null)
    [ -n "$warm" ] && tr '\0' ' ' < "/proc/$warm/cmdline" 2>/dev/null | grep -q 'watch[.]sh'
}
live_ready() {   # dies with @@busy until a changed mode can go into the game (PAD-2704)
    # as startmode: a boot saved with one in it would be another game's boot, and ask for a file that is gone later.
    # The game's "armed:" line comes after watch.sh wrote padwarm.pid, so a save about to begin is seen too
    if warming || ! grep -q 'armed:' "$DUMP/mode.log" 2>/dev/null; then
        echo "@@busy"
        exit 4
    fi
}
code_mode_name() {   # code_mode_name <name>  -> dies unless it is a plain [a-z0-9_-] folder name
    case "$1" in
        # letters spelled out, not a-z: macOS's bash 3.2 matches a range by the
        # locale's collation, where a-z also takes capitals
        # a dash too (PAD-1669: a video mode made in the app has its title's dashes, night-harbour), never first
        ""|-*|*[!abcdefghijklmnopqrstuvwxyz0123456789_-]*)
            die "a code mode's trigger name is [a-z0-9_-] only, not '$1'" ;;
    esac
}
slot_name() {   # slot_name <K> <suffix>
    case "$1" in
        0) echo "mode.$2" ;;
        [1-7]) echo "mode$1.$2" ;;
        *) die "a slot is 0 to 7, not '$1'" ;;
    esac
}
#: WHO STOPS THIS ACCOUNT WRITING <dir>, printed, and 0 - or nothing, and 1, when it can.
#: The Emulate tab's Start with save states launches as root, and a first Start on a
#: machine UNPACKS the guest filesystem as root (PAD-140 met it), so its lib belongs to
#: root. Try it installs as the desktop user; cp's "Permission denied" names no remedy.
blocker() {   # blocker <dir>
    [ -w "$1" ] && [ -x "$1" ] && return 1
    echo "$1 belongs to $(stat -c %U "$1" 2>/dev/null || echo another account), not $(id -un)"
}
#: THE COMMAND THAT HANDS <dir> BACK, for the person to paste into a Windows prompt. A
#: machine with more than one distro (PAD-Runtime beside a Ubuntu) runs a bare `wsl` in
#: its DEFAULT distro, which is not always the one the rig lives in; inside WSL the
#: distro's own name is in WSL_DISTRO_NAME, so the command names it when it can.
fix_line() {   # fix_line <dir>
    if [ -n "${WSL_DISTRO_NAME:-}" ]; then
        echo "wsl -d $WSL_DISTRO_NAME -u root chown -R $(id -un):$(id -gn) $1"
    else
        echo "wsl -u root chown -R $(id -un):$(id -gn) $1"
    fi
}
#: Dies, with the sentence and the fix, when this account cannot write the two
#: directories an install writes. check and install run exactly this, so what check
#: passes install passes - the whole point of asking before a build.
refuse_if_blocked() {
    for d in "$LIB" "$DUMP"; do
        why=$(blocker "$d") && die "cannot put the modes in the emulator: $why (an emulator run" \
            "as root made it). Hand it back with: $(fix_line "$d")"
    done
    return 0
}

# EVERY RIG THE SAME (PAD-305). Rig N >= 1 is the ordinary rig seen through its
# own overlay (padpath.sh RIG SLOTS), and a run mounts it only when it STARTS -
# after this install. So the overlay goes up here first (pad_slot_ready: a no-op
# when it is up, a mount as root, and the one-line `slot.sh up` remedy as the
# desktop user, which the app runs as root before the install). Never install
# into the bare mount point of an unmounted rig: the run's mount would hide
# every file put there and the modes would silently not be in the game.
pad_slot_ready || die "rig $PAD_SLOT's own filesystem is not mounted, so the modes cannot be put in it (the app mounts it before an install; by hand: wsl -u root -e bash $RIG/slot.sh up $PAD_SLOT)"
[ -d "$ROOT" ] || die "no guest rootfs at $ROOT - set up the emulator first"
mkdir -p "$DUMP" || die "cannot create $DUMP"
cmd=${1:-}
case "$cmd" in
    check)
        refuse_if_blocked
        echo "[tryit] the rig is ready for the modes"
        ;;
    install)
        S=${2:-}
        [ -d "$S" ] || die "no stage folder: $S"
        [ -f "$S/pad_mode.so" ] || die "the stage has no pad_mode.so"
        [ -f "$S/game.port" ] || die "the stage has no game.port"
        refuse_if_blocked
        # cardmodes.from is cardmodes.sh's marker over the files IT put here (a card's own
        # modes): they go, so its marker goes with them, and it re-writes it after an
        # install of its own. A marker left over files that are now somebody else's would
        # have a later stock run take THOSE out.
        rm -f "$DUMP"/mode.cfg "$DUMP"/mode[1-7].cfg "$DUMP"/mode.start "$DUMP"/mode[1-7].start \
              "$DUMP"/mode.stop "$DUMP"/mode.clip "$DUMP"/mode.log "$DUMP"/cardmodes.from \
              "$DUMP"/blk_* "$DUMP"/*.assets "$DUMP"/*.padgfx "$DUMP"/stock.cfg "$DUMP"/clips.cfg "$DUMP"/sounds.cfg "$DUMP"/picture.cfg "$DUMP"/settings.cfg "$DUMP"/scenes.cfg "$DUMP"/scn_*.radium "$DUMP"/attract.cfg "$DUMP"/coop.cfg "$DUMP"/idle.cfg "$DUMP"/wifiqr.cfg "$DUMP"/icnotice.cfg "$DUMP"/playtimes.cfg "$DUMP"/handicap.cfg "$DUMP"/access.cfg "$DUMP"/captions.cfg "$DUMP"/comp.cfg "$DUMP"/cabshow.cfg "$DUMP"/cabrec[0-7].bin "$DUMP"/addcab.cfg "$DUMP"/scorefeed.cfg "$DUMP"/speaker.cfg "$DUMP"/speaker.sh "$DUMP"/shairport-sync "$DUMP"/dlna-speaker "$DUMP"/records.cfg "$DUMP"/saved.cfg "$DUMP"/videomodes.cfg "$DUMP"/battleidle.cfg "$DUMP"/battle[amrcpths]*.cfg "$DUMP"/buttons.cfg "$DUMP"/startmenu.cfg "$DUMP"/padmenu.cfg "$DUMP"/history.cfg "$DUMP"/quiet.cfg "$DUMP"/race.cfg "$DUMP"/duel.cfg "$DUMP"/timedgame.cfg "$DUMP"/modeselect.cfg "$DUMP"/gamecheck.on \
              "$DUMP"/census.mark "$DUMP"/soundlog.only "$DUMP"/live_*.swap "$DUMP"/live_*.done "$DUMP"/live_*.tmp \
              "$LIB"/pad_live_*.so
        put "$S/pad_mode.so" "$LIB/pad_mode.so" || die "could not copy the mode object into $LIB"
        put "$S/game.port" "$DUMP/game.port" || die "could not copy the port into $DUMP"
        # the Modes tab's Check this game: the object logs what the game sends (mode_file.c)
        if [ -f "$S/gamecheck.on" ]; then
            put "$S/gamecheck.on" "$DUMP/gamecheck.on" || die "could not copy gamecheck.on"
        fi
        # PAD-1071: the Emulate tab's stage for a boot with no runtime of its own - the object hooks the
        # sound worker for the Sound and video log and nothing else (modes/soundlog.sh)
        if [ -f "$S/soundlog.only" ]; then
            put "$S/soundlog.only" "$DUMP/soundlog.only" || die "could not copy soundlog.only"
        fi
        n=0
        for f in "$S"/mode.cfg "$S"/mode[1-7].cfg; do
            [ -f "$f" ] || continue
            put "$f" "$DUMP/$(basename "$f")" || die "could not copy $(basename "$f")"
            n=$((n + 1))
        done
        # item 160: the counts-as table of the game's own rules, read beside the mode files
        if [ -f "$S/stock.cfg" ]; then
            put "$S/stock.cfg" "$DUMP/stock.cfg" || die "could not copy stock.cfg"
        fi
        # PAD-446: the clips that play one of several at random, read beside the mode files
        if [ -f "$S/clips.cfg" ]; then
            put "$S/clips.cfg" "$DUMP/clips.cfg" || die "could not copy clips.cfg"
        fi
        # PAD-494: the music modes, read beside the mode files
        if [ -f "$S/sounds.cfg" ]; then
            put "$S/sounds.cfg" "$DUMP/sounds.cfg" || die "could not copy sounds.cfg"
        fi
        # PAD-537: the picture settings, read beside the mode files
        if [ -f "$S/picture.cfg" ]; then
            put "$S/picture.cfg" "$DUMP/picture.cfg" "$DUMP/settings.cfg" || die "could not copy picture.cfg"
        fi
        # PAD-1382: the settings sharing the MORE SETTINGS rows, read beside the mode files
        if [ -f "$S/settings.cfg" ]; then
            put "$S/settings.cfg" "$DUMP/settings.cfg" || die "could not copy settings.cfg"
        fi
        # BOOT MENU FLIPPER: where the row's value is, for padmenu.so (it looks in /dump in the rig)
        if [ -f "$S/padmenu.cfg" ]; then
            put "$S/padmenu.cfg" "$DUMP/padmenu.cfg" || die "could not copy padmenu.cfg"
        fi
        # image sets: which scene file a screen reads by IMAGE SET, and the variants' own files beside it
        if [ -f "$S/scenes.cfg" ]; then
            put "$S/scenes.cfg" "$DUMP/scenes.cfg" || die "could not copy scenes.cfg"
            for f in "$S"/scn_*.radium; do
                [ -f "$f" ] || continue
                put "$f" "$DUMP/$(basename "$f")" || die "could not copy $(basename "$f")"
            done
        fi
        # PAD-782: the owner's attract items, read beside the mode files
        if [ -f "$S/attract.cfg" ]; then
            put "$S/attract.cfg" "$DUMP/attract.cfg" || die "could not copy attract.cfg"
        fi
        # PAD-1017: co-op play, read beside the mode files
        if [ -f "$S/coop.cfg" ]; then
            put "$S/coop.cfg" "$DUMP/coop.cfg" || die "could not copy coop.cfg"
        fi
        # PAD-1022: inactivity pausing the game's timers, read beside the mode files
        if [ -f "$S/idle.cfg" ]; then
            put "$S/idle.cfg" "$DUMP/idle.cfg" || die "could not copy idle.cfg"
        fi
        # PAD-1894: phone Wi-Fi QR codes, read beside the mode files
        if [ -f "$S/wifiqr.cfg" ]; then
            put "$S/wifiqr.cfg" "$DUMP/wifiqr.cfg" || die "could not copy wifiqr.cfg"
        fi
        # PAD-2389: the power-up notice that Insider Connected is off, read beside the mode files
        if [ -f "$S/icnotice.cfg" ]; then
            put "$S/icnotice.cfg" "$DUMP/icnotice.cfg" || die "could not copy icnotice.cfg"
        fi
        # PAD-1033: a handicap for each player, read beside the mode files
        if [ -f "$S/handicap.cfg" ]; then
            put "$S/handicap.cfg" "$DUMP/handicap.cfg" || die "could not copy handicap.cfg"
        fi
        # PAD-1589: colour-blind insert colours and spoken scores, read beside the mode files
        if [ -f "$S/access.cfg" ]; then
            put "$S/access.cfg" "$DUMP/access.cfg" || die "could not copy access.cfg"
            if [ -f "$S/captions.cfg" ]; then    # PAD-2337: the callouts' words
                put "$S/captions.cfg" "$DUMP/captions.cfg" || die "could not copy captions.cfg"
            fi
        fi
        # PAD-1040: the card's expression light shows, read beside the mode files
        if [ -f "$S/cabshow.cfg" ]; then
            put "$S/cabshow.cfg" "$DUMP/cabshow.cfg" || die "could not copy cabshow.cfg"
        fi
        # PAD-1516: the recordings of a game's cabinet lights its shows play, beside it
        for _rec in "$S"/cabrec[0-7].bin; do
            [ -f "$_rec" ] || continue
            put "$_rec" "$DUMP/$(basename "$_rec")" || die "could not copy $(basename "$_rec")"
        done
        # PAD-1448: the cabinet lights the card adds (on the Cabinet Lights board, node 2), read beside them
        if [ -f "$S/addcab.cfg" ]; then
            put "$S/addcab.cfg" "$DUMP/addcab.cfg" || die "could not copy addcab.cfg"
        fi
        # PAD-1041: Prolonged Competition on the start menu, read beside the mode files
        if [ -f "$S/comp.cfg" ]; then
            put "$S/comp.cfg" "$DUMP/comp.cfg" || die "could not copy comp.cfg"
        fi
        # PAD-1204: the score feed, read beside the mode files
        if [ -f "$S/scorefeed.cfg" ]; then
            put "$S/scorefeed.cfg" "$DUMP/scorefeed.cfg" || die "could not copy scorefeed.cfg"
        fi
        # PAD-2714: the machine as a speaker: its settings, and the script and the two receivers the runtime starts
        if [ -f "$S/speaker.cfg" ]; then
            for f in speaker.sh shairport-sync dlna-speaker speaker.cfg; do
                put "$S/$f" "$DUMP/$f" || die "could not copy $f"
            done
            chmod 755 "$DUMP/speaker.sh" "$DUMP/shairport-sync" "$DUMP/dlna-speaker" || die "could not make the speaker's programs runnable"
        fi
        # PAD-1280: the owner's records on the game's high scores, read beside the mode files
        if [ -f "$S/records.cfg" ]; then
            put "$S/records.cfg" "$DUMP/records.cfg" || die "could not copy records.cfg"
        fi
        # PAD-1402: the modes' saved progress (the store itself, pad_saved_progress, is the machine's: never cleared)
        if [ -f "$S/saved.cfg" ]; then
            put "$S/saved.cfg" "$DUMP/saved.cfg" || die "could not copy saved.cfg"
        fi
        # PAD-1790: the service menu's GAME HISTORY row, read by the runtime (hist_arm)
        if [ -f "$S/history.cfg" ]; then
            put "$S/history.cfg" "$DUMP/history.cfg" || die "could not copy history.cfg"
        fi
        # PAD-2339: the QUIET HOURS row, the times and the level, read by the runtime (quiet_arm)
        if [ -f "$S/quiet.cfg" ]; then
            put "$S/quiet.cfg" "$DUMP/quiet.cfg" || die "could not copy quiet.cfg"
        fi
        # PAD-2470: the PLAY TIMES row, the times and the PIN, read by the runtime (lock_arm)
        if [ -f "$S/playtimes.cfg" ]; then
            put "$S/playtimes.cfg" "$DUMP/playtimes.cfg" || die "could not copy playtimes.cfg"
        fi
        # PAD-2461: the RACE YOUR BEST row and its letters, read by the runtime (race_arm)
        if [ -f "$S/race.cfg" ]; then
            put "$S/race.cfg" "$DUMP/race.cfg" || die "could not copy race.cfg"
            put "$S/race.padgfx" "$DUMP/race.padgfx" || die "could not copy race.padgfx"
        fi
        # PAD-2600: the DUEL row and its letters, read by the runtime (race_arm)
        if [ -f "$S/timedgame.cfg" ]; then
            put "$S/timedgame.cfg" "$DUMP/timedgame.cfg" || die "could not copy timedgame.cfg"
        fi
        if [ -f "$S/duel.cfg" ]; then
            put "$S/duel.cfg" "$DUMP/duel.cfg" || die "could not copy duel.cfg"
            put "$S/duel.padgfx" "$DUMP/duel.padgfx" || die "could not copy duel.padgfx"
        fi
        # Simon (2026-12-14): the start menu's countdown, caption swap and ends (smc_arm)
        if [ -f "$S/startmenu.cfg" ]; then
            put "$S/startmenu.cfg" "$DUMP/startmenu.cfg" || die "could not copy startmenu.cfg"
        fi
        # PAD-2004: the service menu's MODE SELECT row and the game's modes for the start menu (msel_arm)
        if [ -f "$S/modeselect.cfg" ]; then
            put "$S/modeselect.cfg" "$DUMP/modeselect.cfg" || die "could not copy modeselect.cfg"
        fi
        # PAD-1668: the service menu's VIDEO MODES row, read by the video modes (pm_video_modes)
        if [ -f "$S/videomodes.cfg" ]; then
            put "$S/videomodes.cfg" "$DUMP/videomodes.cfg" || die "could not copy videomodes.cfg"
        fi
        # PAD-2078: the service menu's BATTLE AUTO QUIT row, read by the battle (pm_cfg_setting)
        if [ -f "$S/battleidle.cfg" ]; then
            put "$S/battleidle.cfg" "$DUMP/battleidle.cfg" || die "could not copy battleidle.cfg"
        fi
        # PAD-2169: the battle's other rows (start menu entry, rounds, combo phase, abilities)
        for f in battlemenu.cfg battlerounds.cfg battletrounds.cfg battlecombo.cfg battlepower.cfg battleallies.cfg battletourney.cfg battlesimple.cfg battlehelper.cfg; do
            if [ -f "$S/$f" ]; then
                put "$S/$f" "$DUMP/$f" || die "could not copy $f"
            fi
        done
        # PAD-1403: the cabinet buttons as shots (the switch ids the card's own program names)
        if [ -f "$S/buttons.cfg" ]; then
            put "$S/buttons.cfg" "$DUMP/buttons.cfg" || die "could not copy buttons.cfg"
        fi
        a=0
        for f in "$S"/*.assets "$S"/*.padgfx; do   # a code mode's own assets (the build's carriers); PAD-1660: a
                                                   # video mode's picture set (pm_gfx_load finds it in /dump)
            [ -f "$f" ] || continue
            put "$f" "$DUMP/$(basename "$f")" || die "could not copy $(basename "$f")"
            a=$((a + 1))
        done
        # ROOT IS ELEVATION, NOT OWNERSHIP (padpath.sh, and cardmodes.sh does the same over
        # what IT installs): the Emulate tab's Start with save states is a root launch
        # carrying the desktop user's rig, so an install made through it lands root-owned,
        # and the user's next Try it, which installs as them, is refused by blocker above.
        # Only what this call put there goes back, never the directories' other contents.
        # A give-back that fails costs nothing today (the files are in place and the
        # game reads them as root), so it is said, not fatal.
        if [ "$(id -u)" = 0 ]; then
            given=("$LIB/pad_mode.so" "$DUMP/game.port")
            for f in "$DUMP"/mode.cfg "$DUMP"/mode[1-7].cfg "$DUMP"/*.assets "$DUMP"/*.padgfx "$DUMP"/stock.cfg "$DUMP"/clips.cfg "$DUMP"/sounds.cfg "$DUMP"/picture.cfg "$DUMP"/settings.cfg "$DUMP"/scenes.cfg "$DUMP"/scn_*.radium "$DUMP"/attract.cfg "$DUMP"/coop.cfg "$DUMP"/idle.cfg "$DUMP"/wifiqr.cfg "$DUMP"/icnotice.cfg "$DUMP"/playtimes.cfg "$DUMP"/handicap.cfg "$DUMP"/access.cfg "$DUMP"/captions.cfg "$DUMP"/comp.cfg "$DUMP"/cabshow.cfg "$DUMP"/cabrec[0-7].bin "$DUMP"/addcab.cfg "$DUMP"/scorefeed.cfg "$DUMP"/speaker.cfg "$DUMP"/speaker.sh "$DUMP"/shairport-sync "$DUMP"/dlna-speaker "$DUMP"/records.cfg "$DUMP"/saved.cfg "$DUMP"/videomodes.cfg "$DUMP"/battleidle.cfg "$DUMP"/battle[amrcpths]*.cfg "$DUMP"/buttons.cfg "$DUMP"/startmenu.cfg "$DUMP"/padmenu.cfg "$DUMP"/history.cfg "$DUMP"/quiet.cfg "$DUMP"/race.cfg "$DUMP"/duel.cfg "$DUMP"/timedgame.cfg "$DUMP"/modeselect.cfg "$DUMP"/gamecheck.on "$DUMP"/soundlog.only; do
                [ -f "$f" ] && given+=("$f")
            done
            pad_give_back "${given[@]}"
            owner=$(pad_owner "$PAD_HOME") || owner=""
            if [ -n "$owner" ] && [ "$owner" != root ] && \
               [ "$(pad_owner "$LIB/pad_mode.so")" != "$owner" ]; then
                echo "[tryit] could not hand the installed files back to $owner; a Try it as" \
                    "$owner may be refused until they are: $(fix_line "$LIB")" >&2
            fi
        fi
        echo "[tryit] installed the mode object, the port, $n mode file(s) and $a code mode asset file(s) in $ROOT"
        ;;
    watch)
        # PAD-2338: says which blocks run, one JSON line a change, and pauses and steps on stdin's word (blkwatch.py)
        exec python3 "$HERE/blkwatch.py"
        ;;
    bot)
        # PAD-2554: flies the ball for the bot that plays a Blocks mode, on stdin's word; JSON lines out (modebot.py).
        # Not while the boot is being saved or a saved one loaded (watch.sh, PAD-2281): the balls are not ours until then
        while warming; do echo '{"wait": "boot"}'; sleep 1; done
        # Nor before this run's attract show is up (gamestate.sh): Start does nothing before that, and one title dies of
        # it. Until the game boots, the slot's switches and log are the last run's: only a log that grows is this run's
        . "$HERE/../gamestate.sh"
        log=$PAD_LOGDIR/gzwatch.log lit=0 was=
        for _ in $(seq 180); do
            while warming; do echo '{"wait": "boot"}'; sleep 1; done
            size=$(stat -c %s "$log" 2>/dev/null)
            if [ -n "$was" ] && [ "${size:-0}" -gt "$was" ]; then
                gs_show_up "$log" && break
                grep -q '\[led\] light show running' "$log" && lit=$((lit + 1))
                [ "$lit" -ge 5 ] && break             # lit, and no clip in this title's attract
            fi
            was=${size:-0}
            echo '{"wait": "show"}'
            sleep 1
        done
        says=$DUMP/modebot.log                        # what became of each ball, for when one goes missing
        { : > "$says"; } 2>/dev/null || says=/dev/null
        exec python3 "$HERE/../modebot.py" 2>"$says"
        ;;
    start)
        name=$(slot_name "${2:-0}" start) || exit 1
        touch "$DUMP/$name" || die "could not write $DUMP/$name"
        echo "[tryit] $name"
        ;;
    start-code)
        n=${2:-}
        code_mode_name "$n"
        touch "$DUMP/$n.start" || die "could not write $DUMP/$n.start"
        echo "[tryit] $n.start"
        ;;
    live)
        so=${2:-}; n=${3:-}; serial=${4:-}
        code_mode_name "$n"
        case "$serial" in ""|*[!0-9]*) die "a change's number is a number, not '$serial'" ;; esac
        [ -f "$so" ] || die "no changed mode at $so"
        live_ready
        put "$so" "$LIB/pad_live_${n}_$serial.so" && chmod 755 "$LIB/pad_live_${n}_$serial.so" \
            || die "could not copy the changed mode into $LIB"
        rm -f "$DUMP/live_$n.done"
        echo "$serial /lib/pad_live_${n}_$serial.so" > "$DUMP/live_$n.tmp" && chmod 666 "$DUMP/live_$n.tmp" \
            && mv -f "$DUMP/live_$n.tmp" "$DUMP/live_$n.swap" || die "could not write $DUMP/live_$n.swap"
        if [ "$(id -u)" = 0 ]; then
            pad_give_back "$LIB/pad_live_${n}_$serial.so" "$DUMP/live_$n.swap"
        fi
        for _ in $(seq 80); do
            got=; said=
            { read -r got said < "$DUMP/live_$n.done"; } 2>/dev/null
            if [ "$got" = "$serial" ]; then
                echo "@@live $said"
                exit 0
            fi
            sleep 0.1
        done
        echo "@@live quiet"
        ;;
    liveready)
        live_ready
        ;;
    livesaid)
        n=${2:-}; serial=${3:-}; got=; said=
        code_mode_name "$n"
        { read -r got said < "$DUMP/live_$n.done"; } 2>/dev/null
        if [ -n "$got" ] && [ "$got" = "$serial" ]; then echo "@@live $said"; else echo "@@live quiet"; fi
        ;;
    startmode)
        r=${2:-}; n=${3:-}; k=${4:-}
        case "$r" in rule|wizard|go|block|gmode|sound|clip) ;;
            *) die "a mode's route is rule, wizard, go, block or gmode (or sound, clip), not '$r'" ;; esac
        if [ "$r" = clip ]; then
            case "$n" in ""|" "*|*[!A-Za-z0-9_.\ /-]*) die "that is not a clip's name: '$n'" ;; esac
            [ "${#n}" -lt 96 ] || die "a clip's name is under 96 characters"
        else
            case "$n" in ""|*[!0-9]*) die "a mode's number is a number, not '$n'" ;; esac
        fi
        if [ -n "$k" ]; then
            [ "$r" = sound ] && [ "${#k}" -eq 16 ] || die "only a sound takes a recording's key, 16 hex digits"
            case "$k" in *[!0-9A-Fa-f]*) die "a recording's key is 16 hex digits, not '$k'" ;; esac
            n="$n $k"
        fi
        # PAD-2289: not while the boot is being saved or a saved one loaded (watch.sh, PAD-2281): the request would
        # be saved with it and come back at every later start, or be lost with the game that is replaced
        if warming; then
            echo "@@busy"
            exit 4
        fi
        # where mode.log ends before the request: the app reads the runtime's answer from there (modelog)
        size=$( [ -f "$DUMP/mode.log" ] && wc -c < "$DUMP/mode.log" | tr -d ' ' )
        echo "@@modelog ${size:-0}"
        echo "$r $n" > "$DUMP/startmode.go.tmp" && chmod 666 "$DUMP/startmode.go.tmp" 2>/dev/null
        mv -f "$DUMP/startmode.go.tmp" "$DUMP/startmode.go" || die "could not write $DUMP/startmode.go"
        echo "[tryit] startmode.go: $r $n"
        ;;
    game)
        python3 "$HERE/../plunge.py" game || die "could not start a game"
        ;;
    replay)
        n=${2:-}; src=${3:-}; seed=${4:-1}; level=${5:-0}; offset=${6:-0}
        code_mode_name "$n"
        [ -f "$src" ] || die "no recording at $src"
        case "$seed$level$offset" in *[!0-9-]*) die "a seed, a level and an offset are numbers" ;; esac
        shift 6 2>/dev/null || shift $#
        for s in "$@"; do case "$s" in ""|*[!0-9]*) die "a step to hold at is a number, not '$s'" ;; esac; done
        rm -f "$DUMP/$n.go"
        put "$src" "$DUMP/$n.inputs" || die "could not write $DUMP/$n.inputs"
        echo "seed $seed level $level offset $offset" > "$DUMP/$n.replay.tmp" && mv -f "$DUMP/$n.replay.tmp" "$DUMP/$n.replay"
        if [ $# -gt 0 ]; then echo "$*" > "$DUMP/$n.holds"; else rm -f "$DUMP/$n.holds"; fi
        chmod 666 "$DUMP/$n.inputs" "$DUMP/$n.replay" 2>/dev/null
        echo "[tryit] $n.replay ($(stat -c %s "$DUMP/$n.inputs") steps, holds: ${*:-none})"
        ;;
    noreplay)
        n=${2:-}
        code_mode_name "$n"
        rm -f "$DUMP/$n.replay" "$DUMP/$n.inputs" "$DUMP/$n.holds" "$DUMP/$n.go"
        echo "[tryit] $n: no replay"
        ;;
    go)
        n=${2:-}
        code_mode_name "$n"
        rm -f "$DUMP/$n.go"
        touch "$DUMP/$n.go" || die "could not write $DUMP/$n.go"
        echo "[tryit] $n.go"
        ;;
    shot)
        [ -n "${2:-}" ] || die "where does the shot go?"
        bash "$HERE/../glshot.sh" "$2"
        ;;
    modelog)
        from=${2:-0}
        case "$from" in ""|*[!0-9]*) from=0 ;; esac
        # wc, not GNU stat -c: the same answer on macOS's BSD tools
        size=$( [ -f "$DUMP/mode.log" ] && wc -c < "$DUMP/mode.log" | tr -d ' ' )
        size=${size:-0}
        echo "@@modelog $size"
        [ "$size" -gt "$from" ] && head -c "$size" "$DUMP/mode.log" 2>/dev/null | tail -c +$(( from + 1 ))
        ;;
    heard)
        # what the run played since two byte offsets: mode.log (its sound lines) and the video
        # host's log (the clips the game asked for). No window has to be open for either.
        # "end" for an offset says only where that log ends now.
        for f in "$DUMP/mode.log:${2:-0}:modelog" "$PAD_LOGDIR/padvid.log:${3:-0}:cliplog"; do
            tag=${f##*:}; f=${f%:*}; from=${f##*:}; f=${f%:*}
            size=$( [ -f "$f" ] && wc -c < "$f" | tr -d ' ' )
            size=${size:-0}
            case "$from" in end) from=$size ;; ""|*[!0-9]*) from=0 ;; esac
            [ "$tag" = cliplog ] && [ "$size" -lt "$from" ] && from=0    # the video host was restarted
            echo "@@$tag $size"
            [ "$size" -gt "$from" ] || continue
            head -c "$size" "$f" 2>/dev/null | tail -c +$(( from + 1 )) \
                | { if [ "$tag" = cliplog ]; then grep ' serving '; else cat; fi; }
        done
        true
        ;;
    stop)
        shift
        for n in "$@"; do       # every name checked BEFORE anything is written
            code_mode_name "$n"
        done
        touch "$DUMP/mode.stop" || die "could not write $DUMP/mode.stop"
        echo "[tryit] mode.stop"
        for n in "$@"; do
            touch "$DUMP/$n.stop" || die "could not write $DUMP/$n.stop"
            echo "[tryit] $n.stop"
        done
        ;;
    push)
        f=${2:-}
        [ -f "$f" ] || die "no mode file: $f"
        name=$(slot_name "${3:-}" cfg) || exit 1
        put "$f" "$DUMP/$name" || die "could not copy it in as $name"
        echo "[tryit] pushed $name"
        ;;
    armed)
        L="$DUMP/mode.log"
        bad=$(grep -a "NOT THIS GAME'S PORT" "$L" 2>/dev/null | tail -n 1)
        if [ -n "$bad" ]; then
            echo "[tryit] $bad"
            exit 3
        fi
        ok=$(grep -a "armed: " "$L" 2>/dev/null | tail -n 1)
        if [ -n "$ok" ]; then
            echo "[tryit] $ok"
            exit 0
        fi
        echo "[tryit] the mode runtime has not said yet whether it hooked the game"
        exit 2
        ;;
    *)
        die "usage: tryit.sh check | install <stage> | start [K] | start-code <name> | stop [NAME...] | push <file> <K> | live <so> <slug> <n> | livesaid <slug> <n> | armed | game | replay <name> <inputs> <seed> <level> <offset> [STEP...] | noreplay <name> | go <name> | shot <png> | watch | modelog [BYTES]"
        ;;
esac
