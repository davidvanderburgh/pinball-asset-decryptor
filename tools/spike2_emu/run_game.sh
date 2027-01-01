#!/bin/bash
# Boot a Stern Spike 2 game binary under qemu-user in an ARM chroot.
#
#   PAD_GAME=<title> run_game.sh
#
# ANY TITLE, not just the one this was written for. The rootfs is shared - it is
# the OS partition and carries no title of its own - and each title is a
# directory under games/ holding its own `game` ELF and assets. Which one boots
# is decided here and nowhere else.
. "$(dirname "$0")/padpath.sh"
# Started by hand in a container without SYS_ADMIN (watch.sh has already done
# this for its own runs): the card mounts in this run's user namespace.
pad_card_ns "$0" "$@" || exit 1
R=$ROOT
S=$RIG

# STRAIGHT OFF THE CARD, with no extraction:
#
#   PAD_CARD=/path/to/<card>.sdcard.raw run_game.sh
#
# cardmount.sh puts the card's games partition on a read-only FUSE mount (see
# there for how that is done without root), and the title directory is bind
# mounted into place inside the namespace below. Extracting a title copies 3-6
# GB and takes minutes; this takes about a second and cannot modify the image.
#
# PAD_GAME_DIR runs a title from a directory ANYWHERE - an extraction that was
# never put under games/, a working copy, a network share. Same bind mount, one
# fewer step. Both take a title that is not in the rootfs and put it there for
# the length of the run without copying it.
# ★ PAD-1279: A PAD TEST CARD'S MENU IS THE CARD'S OWN, AS IT IS. There are no
# games trees to resolve and none to boot: the selector reads testcard=on and
# stays in its TEST CARD menu, showing the files under test_dir=/games/testcard -
# which is this run's title bind (cardmount.sh answers <p3>/testcard as the title
# of a test card, watch.sh exports PAD_TESTCARD=1). So the card's images.conf goes
# over verbatim but for media= and font= (paths on the card's rootfs, handed over
# with --media exactly as for any card), with its media, and SEL_DIRS names the
# one bind that is already in place. Called from the selector block below.
sel_testcard() {
    python3 "$S/parts.py" --rootfs-file /usr/local/codeselect/images.conf "$PAD_CARD" 2>/dev/null \
        | tr -d '\r' | grep -vE '^[[:space:]]*(media|font)[[:space:]]*=' > "$R/dump/codeselect.conf"
    : > "$R/dump/codeselect.cardidx"
    rm -rf "$R/dump/media" 2>/dev/null
    python3 "$S/parts.py" --rootfs-dir /usr/local/codeselect/media "$R/dump" "$PAD_CARD" >/dev/null 2>&1
    if [ "$(id -u)" = 0 ] && [ -d "$R/dump/media" ]; then
        local o
        o=$(stat -c %U "$PAD_HOME" 2>/dev/null)
        [ -n "$o" ] && [ "$o" != root ] && chown -R "$o" "$R/dump/media" 2>/dev/null
    fi
    # ★ AND ITS MENU PROGRAM IS THE CARD'S OWN TOO (Simon, 2026-11-22: "PAD runs the test
    # card as a normal image. That way it will always be version independent"). The
    # emulator used to run PAD's own build of the menu (buildselect.sh, from the sources
    # of whichever PAD started the run) in place of the one on the card, so a card made
    # by a newer PAD showed an older menu: a test video it did not know was dropped
    # without a word, and the buttons on the glass were not the card's. The card's
    # /usr/local/codeselect comes over beside its media and that program runs; PAD's
    # build stands in only when the card has none.
    #   ONLY A PROGRAM THAT KNOWS EVERY OPTION THE RIG GIVES IT (PR #44 review): the menu
    # refuses an option it does not know and exits, and a test card's menu ending ends the
    # run. Every option in SEL_OPTS predates test cards (2026-11-16), but the next one the
    # rig passes would stop every older card emulating; such a card gets PAD's build.
    local f miss=""
    rm -rf "$R/dump/cardmenu" 2>/dev/null
    if python3 "$S/parts.py" --rootfs-dir /usr/local/codeselect "$R/dump/cardmenu" "$PAD_CARD" >/dev/null 2>&1 \
        && [ -s "$R/dump/cardmenu/codeselect/codeselect" ]; then
        for f in $SEL_OPTS; do
            grep -aqF -- "$f" "$R/dump/cardmenu/codeselect/codeselect" || miss="$miss $f"
        done
    fi
    if [ -n "$miss" ]; then
        echo "[select] this test card's menu program does not know$miss: PAD's own build stands in"
    elif [ -s "$R/dump/cardmenu/codeselect/codeselect" ]; then
        chmod 755 "$R/dump/cardmenu/codeselect/codeselect"
        SEL_BIN=/dump/cardmenu/codeselect/codeselect
        [ -s "$R/dump/cardmenu/codeselect/font.ttf" ] && SEL_FONT="--font /dump/cardmenu/codeselect/font.ttf"
        if [ "$(id -u)" = 0 ]; then
            local u
            u=$(stat -c %U "$PAD_HOME" 2>/dev/null)
            [ -n "$u" ] && [ "$u" != root ] && chown -R "$u" "$R/dump/cardmenu" 2>/dev/null
        fi
        echo "[select] the card's own menu program runs: $(grep -a -o -m1 'codeselect [0-9][0-9.]* - ' "$R$SEL_BIN" | sed 's/ - $//')"
    else
        echo "[select] this test card carries no menu program of its own: PAD's own build stands in"
    fi
    SEL_N=1
    SEL_DIRS="testcard"$'\t'"$CARD_SRC"$'\n'
    echo "[select] a PAD test card: its own menu, $(grep -cE '^[[:space:]]*test_(image|video|scene|sound)[[:space:]]*=' "$R/dump/codeselect.conf") file(s) of its own in /games/testcard, $( [ -d "$R/dump/media" ] && ls "$R/dump/media" | wc -l || echo 0) media file(s)"
}

CARD_SRC=""
# the menu program the boot selector runs: PAD's own build, or a test card's own (sel_testcard).
# Exported: the selector runs inside `bash -s` below, which a plain variable does not reach.
SEL_BIN=/usr/local/codeselect/codeselect
SEL_FONT=""
export SEL_BIN SEL_FONT
# every option the selector's launch line can pass (sel_testcard checks that a card's own
# program knows them all; tests/test_pad1279_test_card_emulate.py keeps the list whole)
SEL_OPTS="--conf --out --input --timeout --log --media --font --no-invert --pick"
if [ -n "${PAD_CARD:-}" ]; then
    CARD_SRC=$(bash "$S/cardmount.sh" "$PAD_CARD" | tail -1)
    [ -d "$CARD_SRC" ] || { echo "[run] could not mount $PAD_CARD" >&2; exit 1; }
    GAME=$(basename "$CARD_SRC")
    mkdir -p "$R/games/$GAME"
    echo "[run] title: $GAME (from the card, not extracted)"
    # ★ ITEM 90 - THE BOOT SELECTOR (PAD_SELECT=1), for a card that carries
    # more than one games partition (mkmulticard.py: the stock p3 plus each
    # extra image's games partition appended as p7, p8...). The machine boots
    # into a menu drawn by /usr/local/codeselect/codeselect before the game;
    # the emulator runs the SAME program, chroot'd into this rootfs, in the
    # INNER namespace below, and binds the partition it chose over
    # games/$GAME before the game execs. Everything it needs is prepared
    # here, outside the namespace, where cardmount.sh and parts.py live:
    #
    #   * every games partition mounted (the primary is the mount above; the
    #     others go to $CARDS/<label>.pN through cardmount.sh --part), and
    #     the token -> directory list handed into INNER as one argument;
    #   * /dump/codeselect.conf in the selector's own images.conf format,
    #     with device tokens p<N> (an opaque string to the selector - on the
    #     machine it is /dev/mmcblk0pN) and the menu text taken from the
    #     card's own /usr/local/codeselect/images.conf when the card was
    #     built with one, so the emulator shows the menu the machine shows;
    #   * the card's media (art, animations, sounds - item 90 v2) copied out
    #     of its rootfs into $R/dump/media, so the menu here looks and sounds
    #     like the machine's.
    #
    # N IMAGES, TWO LAYOUTS (mkmulticard.py --layout): `parts` puts one extra
    # image's games partition on p7 verbatim; `multi` makes p7 ONE ext4 holding
    # img1/, img2/ ... - each a complete games tree - because the card's kernel
    # exposes p1..p7 only. parts.py --list-games prints a fifth field for a
    # tree inside such a partition (`7 <lba> <off> <title> img1`), the
    # device token is then `p7:img1` (the machine's is /dev/mmcblk0p7:img1),
    # and the directory bound over games/$GAME is <p7 mount>/img1/<title>.
    # cardmount.sh mounts p7 once and answers "$MNT/img1" for it (its last
    # line must stay one component under the mount for watch.sh's teardown).
    #
    # PAD_GAME stays the PRIMARY's title: the node identity, the census and
    # the derived tables were all taken from it before this script ran, and
    # a card whose images share one title directory (two builds of the same
    # title) is the only kind this design is for. A refusal, not a silent
    # fallback, when the selector is not built: a run that asked for a menu
    # and got the primary without a word is the fault every gate in this rig
    # exists for.
    #
    # PAD_SELECT=1 IS THE ANSWER HERE, NOT THE QUESTION (2026-09-02). Whether
    # a menu is wanted is decided ONCE, by watch.sh, from the card itself
    # (pad_select_wanted -> parts.py --multiboot, the one definition of a
    # multi-boot card) and handed down as a plain 1 or 0 in this script's
    # environment - so a run that mounted the extra partitions cannot then
    # decide against a menu, and a run that did not cannot decide for one.
    # `= 1` rather than `-n` for exactly that reason: 0 is a real answer now
    # and it means no. Started by hand instead of through watch.sh
    # (runbridge.sh, runlim.sh, savetest*.sh), an unset PAD_SELECT still means
    # no menu - the behaviour those measurement scripts have always had, and
    # they have no selector built to run one with.
    SEL_DIRS=""
    if [ "${PAD_SELECT:-}" = 1 ]; then
        # ★ A MENU THE CARD ASKED FOR MUST NEVER STOP THE RUN (2026-09-02).
        #
        # Every refusal in this block was written when PAD_SELECT meant "the
        # user asked for a menu", and refusing was the right answer: handing
        # them the primary without a word is the silent-fallback fault every
        # gate in this rig exists to stop. Since the CARD started answering
        # that question the same refusals would let a card make the emulator
        # refuse to START - an unbuilt selector, a partition fuse2fs will not
        # open - over a menu nobody asked for. PAD_SELECT_AUTO (padpath.sh,
        # exported by watch.sh) is the provenance: 1 = the card decided.
        #
        # SEL_GIVEUP is how an abandoned menu gets past the steps that follow
        # it - this block is a sequence, and there is nothing left to mount,
        # write or copy once there is no menu to prepare.
        SEL_GIVEUP=""
        # Every refusal that EXITS leaves through `rmdir "$R/games/$GAME"`:
        # the stub the mkdir above made is the bind mountpoint, and the EXIT
        # trap that removes it is not installed until further down - so an
        # early exit used to leave an empty games/<title> behind, which the
        # Emulate tab then offered as an extracted title (see the trap).
        sel_giveup() {
            SEL_DIRS=""; SEL_GIVEUP=1
            if [ "${PAD_SELECT_AUTO:-}" = 1 ]; then
                echo "[select] no menu on this run: $1" >&2
                echo "[select]   the CARD asked for the menu, nobody typed" >&2
                echo "[select]   PAD_SELECT=1, so this run boots the primary" >&2
                echo "[select]   image rather than refusing to start." >&2
                return 0
            fi
            echo "[run] PAD_SELECT=1 was asked for, but $1" >&2
            echo "[run]   (buildselect.sh builds the selector; watch.sh does" >&2
            echo "[run]   that itself. PAD_SELECT=0 boots without a menu.)" >&2
            rmdir "$R/games/$GAME" 2>/dev/null
            exit 1
        }
        [ -x "$PAD_SELECT_BIN" ] \
            || sel_giveup "the boot selector is not built ($PAD_SELECT_BIN is missing)"
        # PAD-1279: a test card's menu is the card's own (sel_testcard, above);
        # SEL_GIVEUP=1 then only skips the multi-boot steps - SEL_DIRS stays set,
        # so the selector below still runs.
        if [ -z "$SEL_GIVEUP" ] && [ "${PAD_TESTCARD:-}" = 1 ]; then
            sel_testcard
            SEL_GIVEUP=1
        fi
        if [ -z "$SEL_GIVEUP" ]; then
            SEL_LIST=$(python3 "$S/parts.py" --list-games "$PAD_CARD" 2>/dev/null)
            [ -n "$SEL_LIST" ] \
                || sel_giveup "no games partition was found on $PAD_CARD"
        fi
        if [ -z "$SEL_GIVEUP" ]; then
        SEL_CARDCONF=$(python3 "$S/parts.py" --rootfs-file /usr/local/codeselect/images.conf "$PAD_CARD" 2>/dev/null | tr -d '\r')
        SEL_N=0; SEL_PRIMARY=""; SEL_IMAGES=""
        while read -r idx _lba _off titles subdir; do
            [ -n "$idx" ] || continue
            tok="p$idx"; [ -n "$subdir" ] && tok="p$idx:$subdir"
            if [ -z "$SEL_PRIMARY" ]; then
                # The first games partition IS the mount above (cardmount's
                # default is exactly `--games`, the first one): reuse it
                # rather than mounting p3 a second time under another name.
                SEL_PRIMARY=$idx; d=$CARD_SRC
            else
                m=$(bash "$S/cardmount.sh" "$PAD_CARD" --part "$idx" | tail -1)
                [ -d "$m" ] || { sel_giveup "partition $idx of $PAD_CARD could not be mounted"; break; }
                if [ -n "$subdir" ]; then
                    # a multi-layout tree: cardmount answered <mount>/imgN for
                    # the FIRST tree; this entry's title dir is one level down
                    # its OWN subdirectory
                    d="$(dirname "$m")/$subdir/${titles%%,*}"
                    [ -d "$d" ] || { sel_giveup "partition $idx of $PAD_CARD holds no $subdir/${titles%%,*}"; break; }
                else
                    d=$m
                fi
            fi
            # 'image=/dev/mmcblk0pN[:sub]|<title>|<subtitle>[|art|anim|music]'
            # on the card -> the same fields here (everything after the
            # device is forwarded verbatim, so the media names ride along);
            # else name it after the partition.
            #
            # READ THE KEY THE WAY conf.c READS IT (2026-09-02): trimmed, and
            # with any spacing around the '=' and the '|'. `^image=` alone
            # read a hand-spaced `image = /dev/...` - which the machine's own
            # parser accepts, and which images.conf.example invites - as a
            # line that names no title, so the menu quietly showed "games
            # partition 7" instead of the card's own words.
            t=$(printf '%s\n' "$SEL_CARDCONF" | sed -n "s#^[[:space:]]*image[[:space:]]*=[[:space:]]*/dev/mmcblk0$tok[[:space:]]*|##p" | head -1)
            case "$t" in
                "")    t="$tok ${titles%%,*}|games partition $idx${subdir:+ $subdir}" ;;
                *"|"*) ;;
                *)     t="$t|" ;;
            esac
            SEL_IMAGES="${SEL_IMAGES}image=$tok|$t"$'\n'
            SEL_DIRS="${SEL_DIRS}$tok"$'\t'"$d"$'\n'
            echo "[select] menu: $SEL_N = $tok ${t%%|*} ($d)"
            SEL_N=$((SEL_N + 1))
        done <<< "$SEL_LIST"
        # THE TEST CARD ENTRY (Simon, 2026-11-23: "a 1.16 vanilla plus the test card"): the
        # card's image=testcard line is a menu entry with no games tree, always the last
        # line, so it goes over as it is and counts toward a menu - one game and the entry
        # is a menu.  SEL_TESTENTRY carries its test_dir= / test_*= lines below.
        SEL_TESTENTRY=$(printf '%s\n' "$SEL_CARDCONF" | grep -m1 -E '^[[:space:]]*image[[:space:]]*=[[:space:]]*testcard[[:space:]]*\|')
        if [ -z "$SEL_GIVEUP" ] && [ -n "$SEL_TESTENTRY" ]; then
            SEL_IMAGES="${SEL_IMAGES}$(printf '%s' "$SEL_TESTENTRY" | sed 's/^[[:space:]]*//')"$'\n'
            echo "[select] menu: $SEL_N = the TEST CARD entry (files in /games/padtest)"
            SEL_N=$((SEL_N + 1))
        fi
        fi
        # ★ THE DECISION AND THE MENU ARE COUNTED FROM DIFFERENT THINGS, so
        # reconcile them HERE (2026-09-02). "Does this card boot into a menu"
        # counts `image=` lines in the card's images.conf; the menu itself is
        # built from what `parts.py --list-games` could actually RESOLVE, and
        # the two disagree whenever an images.conf names a tree this image no
        # longer carries. ONE TREE IS NOT A MENU - it is a countdown in front
        # of the only thing it could boot - so say so and boot it.
        if [ -z "$SEL_GIVEUP" ] && [ "${SEL_N:-0}" -lt 2 ]; then
            echo "[select] ${SEL_N:-0} games tree(s) resolved on this card - there is" >&2
            echo "[select]   nothing to choose between, so no menu is shown." >&2
            SEL_DIRS=""; SEL_GIVEUP=1
        fi
        if [ -z "$SEL_GIVEUP" ]; then
        # ★ THE CARD'S GROUP LINES, CARRIED ONLY WHEN THE INDEXES LINE UP
        # (item 106). A `group=` line names its members by IMAGE INDEX, and
        # the indexes here are positions in what `parts.py --list-games`
        # RESOLVED, not positions in the card's own images.conf. They coincide
        # exactly when the two counts agree; when they do not - an images.conf
        # naming a tree this image no longer carries - a carried group line
        # would name the wrong builds, which is worse than not offering the
        # card at all. So it is dropped, out loud.
        SEL_GROUPS=""
        if printf '%s\n' "$SEL_CARDCONF" | grep -qE '^[[:space:]]*group[[:space:]]*='; then
            SEL_CARDN=$(printf '%s\n' "$SEL_CARDCONF" | grep -cE '^[[:space:]]*image[[:space:]]*=')
            if [ "${SEL_CARDN:-0}" = "$SEL_N" ]; then
                # EACH LINE WITH THE PLACE IT SAT, as "<images before it>\t<line>".
                # A group card sits in the menu where its line sits, and that is
                # not always in front of its first member: a KEEPING group adds a
                # card over images that stay, so it can sit anywhere - David's own
                # layout has it LAST.
                SEL_GROUPS=$(printf '%s\n' "$SEL_CARDCONF" | awk '
                    /^[[:space:]]*image[[:space:]]*=/ { n++; next }
                    /^[[:space:]]*group[[:space:]]*=/ {
                        line = $0
                        sub(/^[[:space:]]*group[[:space:]]*=[[:space:]]*/, "", line)
                        printf "%d\tgroup=%s\n", n, line
                    }')
                echo "[select] menu: $(printf '%s\n' "$SEL_GROUPS" | grep -c .) group line(s) carried from the card"
            else
                echo "[select] the card names $SEL_CARDN image(s) but $SEL_N resolved here, so its" >&2
                echo "[select]   group line(s) are DROPPED: the member indexes would not line up." >&2
            fi
        fi
        # The card's own default highlight, when it has one and it is in
        # range; /data/codeselect.last (the selector's own memory, and
        # $R/data persists across runs here) wins over it inside codeselect.
        SEL_DEFAULT=$(printf '%s\n' "$SEL_CARDCONF" | sed -n 's/^[[:space:]]*default[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -1)
        [ -n "$SEL_DEFAULT" ] && [ "$SEL_DEFAULT" -lt "$SEL_N" ] || SEL_DEFAULT=0
        # ★ THE CARD'S OWN COUNTDOWN, on the same footing as its default and
        # its sound keys (2026-09-02). `timeout=` was the one key of the
        # card's images.conf this script overwrote unconditionally, so a
        # machine set to wait 5 s (or for ever) waited 30 in the emulator.
        # PAD_SELECT_TIMEOUT still wins - it is the knob for trying a
        # different countdown without rebuilding a card - and the resolved
        # answer is EXPORTED, because the selector's own --timeout is written
        # inside the namespace below from ${PAD_SELECT_TIMEOUT:-30}: a card
        # timeout that reached the conf and not the command line would be
        # overridden by the flag it was meant to fill in.
        SEL_TIMEOUT=$(printf '%s\n' "$SEL_CARDCONF" | sed -n 's/^[[:space:]]*timeout[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -1)
        [ -n "${PAD_SELECT_TIMEOUT:-}" ] && SEL_TIMEOUT=$PAD_SELECT_TIMEOUT
        case "$SEL_TIMEOUT" in ''|*[!0-9]*) SEL_TIMEOUT=30 ;; esac
        export PAD_SELECT_TIMEOUT="$SEL_TIMEOUT"
        {
            echo "# written by run_game.sh for the boot selector (item 90)"
            echo "# device tokens are p<N>[:imgK] = partition N [tree imgK] of $PAD_CARD"
            # A GROUP CARD SITS WHERE ITS LINE SAT ON THE CARD, so each one
            # goes back at the same count of image lines - conf.c lays the
            # cards out in line order, and a line put anywhere else would show
            # the menu in a different order from the card's own.  The place
            # travels with the line (see SEL_GROUPS): deriving it from the
            # first member is right only for a group that hides its members,
            # and a KEEPING group's `+1-2` does not even start with a digit,
            # so the line was being dropped without a word.
            printf '%s' "$SEL_IMAGES" | awk -v groups="$SEL_GROUPS" '
                BEGIN {
                    n = split(groups, g, "\n")
                    for (k = 1; k <= n; k++) {
                        tab = index(g[k], "\t")
                        if (g[k] == "" || tab == 0) continue
                        pos = substr(g[k], 1, tab - 1) + 0
                        before[pos] = before[pos] substr(g[k], tab + 1) "\n"
                    }
                }
                { if ((NR - 1) in before) printf "%s", before[NR - 1]; print }
                # ...and one that sat after every image has no line to go in
                # front of, which is where a RANDOM card over the whole list sits
                END { if (NR in before) printf "%s", before[NR] }'
            echo "default=$SEL_DEFAULT"
            # ★ AND THE CARD THE COUNTDOWN LANDS ON, when the card names one
            # (item 106). `default=` names an IMAGE, and a RANDOM card whose
            # members keep their own cards is not one - no image index resolves
            # to it - so a card meant to power up on "surprise me" says which
            # CARD with default_card=. Carried on the SAME gate as the group
            # lines above: without them there is no such card here, and the
            # number would name a different one.
            if [ -n "$SEL_GROUPS" ]; then
                printf '%s\n' "$SEL_CARDCONF" \
                    | sed -n 's/^[[:space:]]*default_card[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/default_card=\1/p' \
                    | head -1
            fi
            echo "timeout=$SEL_TIMEOUT"
            # the card's sound, volume and LOOK keys, verbatim (media= and
            # font= are NOT copied: both are paths on the card's own rootfs,
            # and the media directory is handed over with --media below).
            # Spacing tolerated on the same rule as the image lines above.
            # ★ heading=, theme= and color_*= were missing until PAD-141: the
            # Multi-boot tab wrote the owner's heading onto the card and this
            # menu still read SELECT GAME CODE in the default colours, so the
            # one place to try a card before flashing it showed a different
            # menu from the card. An empty heading= rides along too - it is a
            # card that asked for no line across the top at all.
            # ...and text_size= with them (PAD-183): the card says how big the
            # titles on its cards are drawn, so the preview has to say it too.
            # ...and counter= / countdown_word= / footer= (PAD-190), same reason:
            # a card whose counter line is off and whose countdown says
            # 'Launching' must preview as that card, not as the default menu.
            # ...and boot_menu= / flip_hold= / flip_guard= (Simon, 2026-11-22): how the card's menu is reached,
            # which this menu (the start-up screen, the right flipper's line) and padmenu.so both read.
            # ...and menu_rows= (Simon, 2026-11-27): the games' BOOT MENU / BOOT MENU TIMER rows may change the card.
            printf '%s\n' "$SEL_CARDCONF" | grep -E '^[[:space:]]*(backdrop|soundtrack|sound_move|sound_confirm|volume|machine_volume|mixer_volume|heading|text_size|counter|countdown_word|footer|theme|settings|back_hold|boot_menu|flip_hold|flip_guard|menu_rows|color_[a-z_]+)[[:space:]]*=' \
                | grep -vE '^[[:space:]]*color_profile[[:space:]]*=' || true
            # ...and the TEST CARD entry's lists, which it is nothing without
            if [ -n "${SEL_TESTENTRY:-}" ]; then
                printf '%s\n' "$SEL_CARDCONF" | grep -E '^[[:space:]]*(test_dir|test|test_image|test_video|test_scene|test_sound)[[:space:]]*=' || true
            fi
            # ★ PAD-307: EACH IMAGE'S BUILT COLOR PROFILE, the lines that put the SETTINGS tile
            # in the menu. They name IMAGE INDEXES, so they ride on the group lines' gate: only
            # when the card's image lines and what resolved here are the same count, or a line
            # would name another build.
            # ★ PAD-495: edition= (no menu; the game's EDITION setting picks an
            # image by its index) rides on the same gate, for the same reason.
            if [ "$(printf '%s\n' "$SEL_CARDCONF" | grep -cE '^[[:space:]]*image[[:space:]]*=')" = "$SEL_N" ]; then
                printf '%s\n' "$SEL_CARDCONF" | grep -E '^[[:space:]]*(color_profile|edition)[[:space:]]*=' || true
            elif printf '%s\n' "$SEL_CARDCONF" | grep -qE '^[[:space:]]*(color_profile|edition)[[:space:]]*='; then
                echo "[select] the card's color_profile / edition line(s) are DROPPED: its image indexes do not line up with what resolved here" >&2
            fi
        } > "$R/dump/codeselect.conf"
        # ★ PAD-226: THE CARD'S OWN INDEX FOR EACH DEVICE, and the store name its
        # scores= line gives it. The menu above counts the trees it found; the
        # card's per-image modes (modes/img<N>) and scores= lines count the
        # card's images.conf lines. `<token><TAB><card index><TAB><scores name>
        # <TAB><hiscores group>` (PAD-1194: the high-score table, apart from the store).
        printf '%s\n' "$SEL_CARDCONF" | awk -F'|' '
            /^[ \t]*image[ \t]*=/ { d = $1; sub(/^[ \t]*image[ \t]*=[ \t]*/, "", d)
                                    gsub(/[ \t]+$/, "", d); sub(/^\/dev\/mmcblk0/, "", d)
                                    dev[n++] = d }
            /^[ \t]*scores[ \t]*=/ { i = $1; sub(/^[ \t]*scores[ \t]*=[ \t]*/, "", i); gsub(/[ \t]/, "", i)
                                     nm = $2; gsub(/^[ \t]+|[ \t]+$/, "", nm); sc[i] = nm }
            /^[ \t]*hiscores[ \t]*=/ { i = $1; sub(/^[ \t]*hiscores[ \t]*=[ \t]*/, "", i); gsub(/[ \t]/, "", i)
                                       nm = $2; gsub(/^[ \t]+|[ \t]+$/, "", nm); hs[i] = nm }
            END { for (k = 0; k < n; k++) printf "%s\t%d\t%s\t%s\n", dev[k], k, sc[k], hs[k] }' \
            > "$R/dump/codeselect.cardidx"
        echo "[select] menu: $SEL_N images; default $SEL_DEFAULT; auto-boot after $SEL_TIMEOUT s"
        # THE MEDIA (item 90 v2): the card's /usr/local/codeselect/media,
        # pulled out of its rootfs with debugfs (parts.py --rootfs-dir, no
        # mount, no root) into $R/dump/media - /dump is self-bound below, so
        # the selector sees it as /dump/media. PAD_SELECT_MEDIA=<host dir>
        # takes a directory of David's own instead, so art and sounds can be
        # tried without rebuilding a card. Cleared first: a previous run's
        # (possibly root-owned, PAD_PIVOT) copy must not masquerade as this
        # card's, and a root run hands the fresh copy back to the rig's user.
        rm -rf "$R/dump/media" 2>/dev/null \
            || echo "[select] WARNING: cannot clear a stale $R/dump/media (another user's?)" >&2
        if [ -n "${PAD_SELECT_MEDIA:-}" ]; then
            if [ -d "$PAD_SELECT_MEDIA" ] && cp -r "$PAD_SELECT_MEDIA" "$R/dump/media"; then
                echo "[select] media: $(ls "$R/dump/media" | wc -l) files from PAD_SELECT_MEDIA=$PAD_SELECT_MEDIA"
            else
                echo "[select] media: PAD_SELECT_MEDIA=$PAD_SELECT_MEDIA is not a readable directory - none" >&2
            fi
        else
            python3 "$S/parts.py" --rootfs-dir /usr/local/codeselect/media "$R/dump" "$PAD_CARD" >/dev/null 2>&1
            if [ -d "$R/dump/media" ]; then
                echo "[select] media: $(ls "$R/dump/media" | wc -l) files from the card's /usr/local/codeselect/media"
            else
                echo "[select] media: none on the card"
            fi
        fi
        if [ "$(id -u)" = 0 ] && [ -d "$R/dump/media" ]; then
            _o=$(stat -c %U "$PAD_HOME" 2>/dev/null)
            [ -n "$_o" ] && [ "$_o" != root ] && chown -R "$_o" "$R/dump/media" 2>/dev/null
        fi
        fi
    fi
elif [ -n "${PAD_GAME_DIR:-}" ]; then
    CARD_SRC=${PAD_GAME_DIR%/}
    [ -x "$CARD_SRC/game" ] || {
        echo "[run] $CARD_SRC holds no game ELF" >&2; exit 1; }
    GAME=$(basename "$CARD_SRC")
    mkdir -p "$R/games/$GAME"
    echo "[run] title: $GAME (from $CARD_SRC)"
fi

# Otherwise the title is PAD_GAME, else whatever games/game already points at
# (the machine's own convention, so reading it is not a rig invention), else the
# only one extracted.
if [ -z "$CARD_SRC" ]; then
    GAME=${PAD_GAME:-}
    if [ -z "$GAME" ]; then
        GAME=$(readlink "$R/games/game" 2>/dev/null); GAME=${GAME%/game}
    fi
    if [ -z "$GAME" ]; then
        GAME=$(cd "$R/games" && ls -d */ 2>/dev/null | tr -d / | head -1)
    fi
    if [ ! -x "$R/games/$GAME/game" ]; then
        echo "[run] no game ELF at "$R/games/$GAME/game"" >&2
        echo "[run] extracted titles: $(cd "$R/games" && ls -d */ 2>/dev/null | tr -d / | tr '\n' ' ')" >&2
        echo "[run] or run it straight off a card: PAD_CARD=<image.raw>" >&2
        exit 1
    fi
    echo "[run] title: $GAME"
fi

# YOUR OWN EDITS, WITHOUT REBUILDING THE CARD (PAD-103).
#
#   PAD_OVERRIDE_DIR=/mnt/c/.../build/emulator-overrides PAD_CARD=... run_game.sh
#
# The app writes the card files an edit touches - patched, and only those - into
# that folder; overrides.sh stages them on the Linux disk and this binds each one
# over the card's copy inside the namespace below. Nothing is rebuilt, the stock
# card is untouched, and its local cache stays valid because it still is the
# stock card.
#
# RESOLVED OUT HERE, BOUND IN THERE: the staging is a plain copy that wants
# $PAD_HOME and can print progress, and neither belongs inside a mount
# namespace. A set that cannot be staged FAILS THE RUN rather than booting
# without it - a run that silently plays the stock sounds while the tab says it
# is testing your edits is worse than one that does not start.
OVERRIDE_SRC=""
if [ -n "${PAD_OVERRIDE_DIR:-}" ]; then
    OVERRIDE_SRC=$(bash "$S/overrides.sh" "$PAD_OVERRIDE_DIR" | tail -1)
    [ -d "$OVERRIDE_SRC" ] || {
        echo "[run] could not stage the overrides at $PAD_OVERRIDE_DIR" >&2
        exit 1; }
fi

# THE CARD'S OWN MODES (the item 149 family follow-up): EMULATING A CARD MEANS WHAT
# BOOTING IT MEANS.
#
# A card that carries modes of our own (/usr/local/padmode on its rootfs partition,
# mode_install.py) loads them itself on a machine: its game_monitor hook preloads the
# object. This rig execs ./game directly and never runs a card's boot chain, so until
# this block such a card booted here with no runtime at all - and with every mode's
# panel over the HUD all game, because a mode's screen is authored visible and hidden
# BY the runtime. modes/cardmodes.sh asks the card the way the boot selector above asks
# it for its menu and media (parts.py, debugfs, no mount, no root; ~0.15 s on a stock
# card over /mnt/c, measured), puts the card's own object, port and mode files in the
# guest through modes/tryit.sh install, and answers with the path to preload.
#
# OUT HERE, NOT IN THE APP, so a card run means the same thing from the Emulate tab,
# from a terminal and inside the macOS container, with no project open and nothing
# ticked. A PAD_MODE_SO that arrived with the launch WINS (the project's override set,
# the Modes tab's Try it, a scripted run): the script then touches nothing and says the
# card's modes are left out. PAD_CARD_MODES=0 opts out. A card without modes is the run
# it has always been: no line, no file, no variable. And it never stops a run - see the
# script's header for every rule. Called with an empty card too (an extracted title, a
# folder): it then only takes out what an earlier card's install of ours left behind.
# PAD-226: whether the modes are the CARD's to decide (nothing the launch brought) - the
# menu below asks the card again for the image it chose, which has a set of its own
[ -z "${PAD_MODE_SO:-}" ] && [ "${PAD_CARD_MODES:-1}" != 0 ] && export PAD_CARDMODES_OWN=1
_cardmode_so=$(bash "$S/modes/cardmodes.sh" "${PAD_CARD:-}" | tail -1)
[ -n "$_cardmode_so" ] && export PAD_MODE_SO="$_cardmode_so"
unset _cardmode_so
# PAD-1071: the Emulate tab's Sound and video log (PAD_SOUNDLOG=1): /dump/soundlog.on for the
# runtime, and - for a boot with no runtime of its own - the tab's stage that hooks the sound worker
# and nothing else (modes/soundlog.sh has the rules). Asked again after the menu below picks an image.
_soundlog_so=$(bash "$S/modes/soundlog.sh" | tail -1)
[ -n "$_soundlog_so" ] && export PAD_MODE_SO="$_soundlog_so"
unset _soundlog_so
# PAD-2616: the app's drawn room follows a run that has PAD's code
[ -f "$S/rig_room.sh" ] && . "$S/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$R"
[ -z "${PAD_MODE_SO:-}" ] || room_stage "$R" "$R/dump" "$R/dump/mode.log"

# THE SHIM NEEDS THE TITLE BY NAME, not just the directory it is told to run
# from, and until 2026-08-23 a CARD run never gave it one.
#
# nb_fident_load() builds `/dump/tables/$PAD_GAME/node_ident.txt` and RETURNS
# EARLY when PAD_GAME is unset, leaving every board to be answered from the
# built-in nb_idents[] - which is godzilla's node set, measured once. chroot
# inherits this environment, so exporting it here is the whole fix.
#
# What it cost: the built-in table claims part 0x2c40102b / variant 0x05 for
# every board on that part, because on godzilla they are all ws2812node.
# turtles' node 12 is a coil4node whose real variant is 0x04, so it graded
# status 7 = Checksum on every card boot and the game answered with the
# "UPDATING NODE BOARD RUNTIME / UPDATE FAILED" banner (item 55). Nodes 2 and
# 14 ARE ws2812node, which is why they graded clean and only one board looked
# broken. This affects every card run of every title, not just turtles - a card
# run is exactly the case where no title name was ever in the environment.
#
# PAD_GAME is also what the derived-table path uses everywhere else, so setting
# it here makes a card run agree with an extracted one instead of quietly
# taking a different code path.
export PAD_GAME="$GAME"

mkdir -p "$R"/dev "$R"/proc "$R"/sys "$R"/data "$R"/dump/log/connectivity "$R"/tmp "$R"/run

# PAD_MEMTOTAL_KB=1048576 makes the guest see a machine with 1 GB, which is
# what an i.MX6 Spike 2 board has, instead of this PC's 31.
#
# OPT-IN, because the theory it was built for turned out to be WRONG. Jaws LE
# dies in memcpy with a null destination, and the plausible story was that the
# game sizes its asset budget from MemTotal and a 32-bit process cannot use
# 31 GB. Reporting 1 GB changed nothing: same crash, same address, after the
# same 125 scene loads. The reasoning about the address space is still sound and
# the knob is still worth having, but it does not get to quietly change how
# every title loads on the strength of a theory that failed its one test.
MEM_KB=${PAD_MEMTOTAL_KB:-}
[ -n "$MEM_KB" ] && awk -v t="$MEM_KB" '
    BEGIN { OFS="" }
    { name=$1; val=$2; unit=$3 }
    name=="MemTotal:"     { val=t }
    name=="MemFree:"      { val=int(t/2) }
    name=="MemAvailable:" { val=int(t*3/4) }
    name=="Buffers:"      { val=int(t/64) }
    name=="Cached:"       { val=int(t/8) }
    name=="SwapTotal:"    { val=0 }
    name=="SwapFree:"     { val=0 }
    { printf "%-15s %8s %s\n", name, val, unit }
' /proc/meminfo > "$R/dump/meminfo" 2>/dev/null
[ -n "$MEM_KB" ] || rm -f "$R/dump/meminfo"

# /games/{game,conagent,data} are symlinks into the title directory on the card
[ -d "$R/games/data" ] && [ ! -L "$R/games/data" ] && rmdir "$R/games/data" 2>/dev/null
ln -sfn "$GAME/game"     "$R/games/game"
ln -sfn "$GAME/conagent" "$R/games/conagent"
ln -sfn "$GAME/data"     "$R/games/data"

# THE ROOT'S OWN null/zero/random/urandom ARE REAL DEVICE NODES (PAD-1840).
# The run binds the host's nodes over them inside its private namespace (below),
# but anything that enters the slot root from outside a run - a side process, a
# chroot proof, the uploader of PAD-1794 - used to find empty plain files:
# /dev/urandom read 0 bytes (openssl could not seed) and writes to /dev/null
# piled up on disk. As root, make them the same char nodes the host has (an
# empty placeholder from an older run is replaced). Unprivileged runs cannot
# mknod and keep the placeholder, which the bind still covers in the run.
if [ "$(id -u)" = 0 ]; then
  for d in null:1:3 zero:1:5 random:1:8 urandom:1:9; do
    n=${d%%:*}; mm=${d#*:}
    [ -c "$R/dev/$n" ] && continue
    rm -f "$R/dev/$n" && mknod -m 666 "$R/dev/$n" c "${mm%:*}" "${mm#*:}" \
      || echo "[run] could not make /dev/$n a device node in the root" >&2
  done
fi
# placeholder files that host device nodes get bind-mounted onto
for f in null zero urandom random tty console spidev1.0 i2c-1 ttymxc1 ttymxc0 rtc mxc_vpu; do
  [ -e "$R/dev/$f" ] || : > "$R/dev/$f"
done

# WHERE THE TITLE'S FILES REALLY ARE, published for anything that needs to read
# them from outside this script. NOT redundant with `games/<title>`: on a card
# or folder run that path is the empty stub created above, and the real
# directory is bind-mounted into it inside the private namespace below, which
# nothing outside the run can see. mktables.py reads this to find the game
# binary and the playfield artwork; gameinfo.py reads it to name the title.
mkdir -p "$R/dump"
{
    echo "name=$GAME"
    echo "dir=${CARD_SRC:-$R/games/$GAME}"
} > "$R/dump/title"

# Virtual node bus: hold the master end of a pty outside the container and
# bind its slave onto /dev/ttymxc1, so the game's serial traffic is captured.
#
# RUN THE RIG'S OWN COPY. This used to exec `$HOME/nodebus.py`, a copy outside
# the checkout that nothing kept in step with the one in git - so the file being
# read here and the file being edited there could differ with no sign.
export PAD_NODEBUS_DIR="$R/dump"
rm -f "$R/dump/nodebus.path"
python3 "$S/nodebus.py" >/dev/null 2>&1 &
NODEBUS_PID=$!
for _ in $(seq 1 50); do [ -s "$R/dump/nodebus.path" ] && break; sleep 0.1; done
NODEBUS_PTY=$(cat "$R/dump/nodebus.path" 2>/dev/null)
echo "[run] node bus pty: ${NODEBUS_PTY:-NONE}"
# The bind mount needs a mountpoint, so a card or folder run creates an empty
# directory under games/ that outlives the run. Left behind it looks exactly
# like an extracted title to anything that lists that directory - the Emulate
# tab offered `elvira3` and `jaws_le` as runnable when both were empty shells.
# rmdir only removes it if it is empty, so an extracted title is never at risk.
STUB=""
[ -n "$CARD_SRC" ] && STUB="$R/games/$GAME"
trap 'kill $NODEBUS_PID 2>/dev/null; [ -n "$STUB" ] && rmdir "$STUB" 2>/dev/null' EXIT

# PAD_PIVOT=1 boots a CHECKPOINTABLE guest (item 13, save states). The default
# path chroots, and criu CANNOT dump a chroot'd task - the ladder measured it:
# "The root task has another root than mntns". So under PAD_PIVOT the guest gets
# its own root via pivot_root instead of chroot, and two binaries have to live
# INSIDE the rootfs, because after the pivot detaches the host tree they are the
# only two things that still need to run:
#   * an x86 STATIC busybox, to umount the old root. The rootfs's own busybox is
#     ARM and would need qemu - which we are about to exec INTO, so it cannot
#     also do the umount. busybox-static puts a native one at /bin/busybox.
#   * qemu itself, because via binfmt the interpreter is on the host tree
#     (/usr/libexec/qemu-binfmt/arm-binfmt-P) and criu could not resolve its
#     mapping once that tree is gone. Exec'd explicitly, env still propagates to
#     the guest exactly as binfmt does (qemu is static, so LD_PRELOAD - an ARM
#     path - is ignored by the host process and seen only by the guest loader).
# Fully OPT-IN: with PAD_PIVOT unset, nothing below changes and the boot is
# byte-for-byte the chroot path it has always been.
PIVOT=${PAD_PIVOT:-}
if [ -n "$PIVOT" ]; then
    # pad_qemu_arm, not `command -v qemu-arm-static`: Ubuntu 26.04 ships the
    # static interpreter as plain qemu-arm (PAD-139).
    QEMU=$(pad_qemu_arm)
    [ -x "$QEMU" ] || { echo "[run] PAD_PIVOT needs a static qemu-arm (qemu-user-static)" >&2; exit 1; }
    # pad_static_busybox (padpath.sh) is the ONE test for this - watch.sh asks
    # it before it requests a pivot at all, and setupcheck.sh asks it before
    # Start is pressed. A run that gets here anyway was asked for by hand.
    if ! pad_static_busybox; then
        echo "[run] PAD_PIVOT needs a STATIC busybox at /bin/busybox (apt install busybox-static)" >&2
        exit 1
    fi
    # ...AND THE PROGRAM THAT DOES THE PIVOT, which this script used to spell
    # as a bare `pivot_root` and never checked for. A machine without it on
    # PATH answers with `bash: pivot_root: command not found` and the run is
    # over - reported 2026-08-11, one release after the busybox fault above and
    # by the same user. pad_pivot_root_cmd knows the three places it can come
    # from (see padpath.sh); the same rules apply to this test as to that one,
    # so watch.sh asks before it requests a pivot and getting here anyway means
    # the pivot was asked for by hand.
    if ! PIVOTROOT=$(pad_pivot_root_cmd); then
        echo "[run] PAD_PIVOT needs pivot_root and this machine has none:" >&2
        echo "[run]   not on PATH, not at /usr/sbin/pivot_root, and the" >&2
        echo "[run]   busybox here has no pivot_root applet." >&2
        echo "[run]   apt install busybox-static     (then start again)" >&2
        exit 1
    fi
    # ★ comm MUST stay "game". The whole rig identifies the guest by comm=game
    # (alive.sh, watch.sh teardown, savestate.sh, status.sh) - it is the ONE
    # stable name across platforms. Under binfmt the kernel takes comm from the
    # original binary's basename, so it is "game" for free; but exec'ing qemu
    # explicitly would make comm "qemu-arm-static" and the guest would vanish
    # from every count. So qemu is copied to a path whose OWN basename is
    # "game" (comm = basename of the exec'd file), and the real ELF is its
    # argument. Measured: without this the headless boot ran fine but pgrep -x
    # game found nothing.
    mkdir -p "$R/.padqemu"
    cp -f "$QEMU" "$R/.padqemu/game"
    cp -f /bin/busybox "$R/busybox"
    echo "[run] PAD_PIVOT: checkpointable boot (pivot_root, explicit qemu)"
fi

# setsid the guest so it leads its own session INSIDE the pid namespace. Without
# it criu refuses the dump: "A session leader of N(1) is outside of its pid
# namespace" - the ns init would otherwise belong to watch.sh's session, which
# is not in the checkpoint. Only under PAD_PIVOT (empty otherwise = byte-for-byte
# the old command, just a stray space); driven through one variable so the big
# INNER heredoc is not duplicated.
SETSID=""
[ -n "$PIVOT" ] && SETSID="setsid"
# THE USER NAMESPACE, and why a checkpointable ROOT run drops it (item 13).
# `-r` maps the caller to root inside a NEW user namespace, which is how an
# UNPRIVILEGED user (david, under watch.sh) gets the mount and chroot caps this
# script needs. But an unprivileged userns is one the kernel FORCES setgroups
# off in, and criu cannot restore the guest's supplementary groups into it -
# the save-state RESTORE dies "Can't setgroups: -22". Real root already holds
# CAP_SYS_ADMIN/CAP_SYS_CHROOT in the initial namespace, so under PAD_PIVOT as
# root the userns is not needed and is dropped: the guest then has NO userns,
# restore is the simple case, and the guest runs as root - which is also how
# the game runs on the real Spike machine. Non-root keeps `-r` (it has no other
# way to get the caps), and such a run is simply not checkpointable, which is
# fine because criu needs root anyway.
#
# ROOT DROPS IT WHETHER OR NOT THERE IS A PIVOT, and the `[ -n "$PIVOT" ]` that
# used to be on this line was an assumption rather than a rule: root runs only
# happened under PAD_PIVOT, so the two were the same condition. They stopped
# being the same when watch.sh learned to withdraw a pivot it cannot do (a WSL
# with no static busybox - see pad_static_busybox), which leaves a run that is
# root AND not pivoted, a combination this script had never taken.
#
# The condition that belongs here is the one the paragraph above argues for:
# `-r` exists to GET the caps, root already has them, so for root it is a
# namespace that buys nothing - and a namespace this rig has already been bitten
# by once (setgroups, above). A root run and a root run without a pivot should
# differ by the pivot and by nothing else.
USERNS="-r"
[ "$(id -u)" = 0 ] && USERNS=""
unshare $USERNS -m -p -f $SETSID bash -s "$R" "$NODEBUS_PTY" "$GAME" "$CARD_SRC" "$PIVOT" \
        "${PIVOTROOT:-}" "$OVERRIDE_SRC" "${SEL_DIRS:-}" "$S" <<'INNER'
R="$1"
NODEBUS_PTY="$2"
GAME="$3"
CARD_SRC="$4"
PIVOT="$5"
# The pivot_root command this machine actually has, resolved OUTSIDE by
# pad_pivot_root_cmd. Passed in rather than looked up here because the lookup
# belongs to the one function that defines it, and because a namespace is a bad
# place to discover a missing program.
PIVOTROOT="$6"
# The staged override set (PAD-103), already on the Linux disk, or empty.
OVERRIDE_SRC="$7"
# The boot selector's menu (item 90): one line per image, in menu order,
# `<partition idx><TAB><mounted title directory>`. Empty on every run that
# did not ask for the selector, and then nothing below reads it.
SEL_DIRS="$8"
# the menu program (sel_testcard: a test card's own), through the environment
SEL_BIN="${SEL_BIN:-/usr/local/codeselect/codeselect}"
# The rig's own directory (item 107): codeselect/materialize.py lives there, and
# the plain variable does not cross into `bash -s`.
S="$9"
# pivot_root needs the new root to BE a mount, and everything mounted below then
# rides the pivot, so the self-bind of $R must come FIRST - before proc/sys/tmp.
# Guarded, so the chroot path is untouched.
[ -n "$PIVOT" ] && mount --bind "$R" "$R"
# procfs needs a PID namespace to mount (see the -p -f on unshare below).
# Without it this silently produced an EMPTY /proc: no /proc/meminfo, and the
# game sizes its asset budget from that, so it loaded no scenes at all.
mount -t proc proc "$R/proc"

# The guest's /proc/meminfo, when PAD_MEMTOTAL_KB asked for one. See where it
# is written, above, for what it is for and why it is not on by default.
if [ -f "$R/dump/meminfo" ]; then
    mount --bind "$R/dump/meminfo" "$R/proc/meminfo"
fi
# A writable fake /sys: the real one has none of the i.MX6 nodes the game reads
# (soc_id, the OTP fuse table, the LVDS backlight), so sysfs is no better here.
mount -t tmpfs tmpfs "$R/sys"
mkdir -p "$R/sys/devices/soc0" "$R/sys/fsl_otp" "$R/sys/class/backlight/backlight_lvds.28" \
         "$R/sys/class/gpio" "$R/sys/class/net" "$R/sys/bus/iio/devices/iio:device0"
# i.MX6Q IS DELIBERATE AND i.MX6DL IS WORSE - DO NOT "CORRECT" THIS.
# libvpu.so.4 reads soc_id and picks vpu_fw_imx6q.bin or vpu_fw_imx6d.bin from
# it. The card ships ONLY vpu_fw_imx6d.bin, so i.MX6Q makes the firmware open
# FAIL - and that failure is what makes vpudec give up quickly and let the boot
# continue. With i.MX6DL the firmware loads, libvpu then tries to bring up VPU
# hardware that does not exist behind the anonymous mmap, and gst_element_
# factory_make("vpudec") NEVER RETURNS: the boot wedges, the audio queue pool is
# never built, and the game produces no PCM at all. Measured both ways.
echo "i.MX6Q"   > "$R/sys/devices/soc0/soc_id"
echo "1.2"      > "$R/sys/devices/soc0/revision"
echo "Freescale i.MX6 Quad/DualLite (Device Tree)" > "$R/sys/devices/soc0/machine"
echo "0x12345678" > "$R/sys/fsl_otp/HW_OCOTP_CFG0"
echo "0x9abcdef0" > "$R/sys/fsl_otp/HW_OCOTP_CFG1"
echo "0x00001122" > "$R/sys/fsl_otp/HW_OCOTP_MAC0"
echo "0x33445566" > "$R/sys/fsl_otp/HW_OCOTP_MAC1"
echo 7   > "$R/sys/class/backlight/backlight_lvds.28/brightness"
echo 7   > "$R/sys/class/backlight/backlight_lvds.28/max_brightness"
echo 7   > "$R/sys/class/backlight/backlight_lvds.28/actual_brightness"
# THIS ATTRIBUTE IS IN CENTI-HERTZ, AND "60" HERE IS WHY stranger_things SAT ON
# "THIS MACHINE WILL NOT OPERATE IN THIS COUNTRY" FOREVER (item 52).
# The game's power-monitor thread (0x4f20b0) computes
#     measured_hz = roundf(strtol(line) / 100.0f)
# and publishes it. The factory frequency check (0x23996c) passes only if that
# lands in 57..63 - or, failing that, if the EEPROM factory config says 50 Hz,
# and that block (52 bytes at EEPROM offset 0) is ALL ZEROS on this rig, so it
# fails both of its checksums and reports nothing. With "60" the game measured
# 60/100 = 1 Hz, missed 57..63, set FG_FACTORY_FREQUENCY_MISMATCH (flag 3) and
# ran screen 8 - whose text is about the COUNTRY, which is what sent four
# passes hunting a country setting that was correct the whole time (the EEPROM
# says U.S.A. at offset 0x140 and its checksum is valid). 6000 = 60.00 Hz.
#
# PAD_MAINS_HZ=50 PLUGS THE MACHINE INTO EUROPEAN MAINS (PAD-149). A 50 Hz
# reading passes that check only on a board built for 50 Hz, which is hwshim's
# PAD_FACTORY_HZ - so 50 here with a US board is the refusal a US machine gives
# in Europe, and 50 with PAD_FACTORY_HZ=50 is a European machine at home.
# Anything other than 50 or 60 is refused and the bench's 60 kept.
MAINS_HZ=60
case "${PAD_MAINS_HZ:-}" in
    50|60) MAINS_HZ=$PAD_MAINS_HZ ;;
    "") ;;
    *) echo "[run] PAD_MAINS_HZ=$PAD_MAINS_HZ is not 50 or 60; the mains stay at 60 Hz" >&2 ;;
esac
[ "$MAINS_HZ" = 60 ] || echo "[run] mains: $MAINS_HZ Hz"
echo $((MAINS_HZ * 100)) > "$R/sys/bus/iio/devices/iio:device0/in_power_frequency"
# ...AND in_power_input IS A FAULT FLAG, NOT A VOLTAGE. The same thread does
#     power_fail = (strtol(in_power_input) != 0)          (0x4f28c8/0x4f28d8)
# and power_sample_get (0x4f205c) reports frequency ZERO whenever that flag is
# set - so the old "120" made the game measure a perfect 60.00 Hz and then
# throw it away. Both values were needed; each alone still refuses. MEASURED
# with PAD_PEEK on the guest's own state, not inferred: with 6000/120 the
# platform block at 0x842cc4+0x274 held float 60.0 while +0x270 held 1, and the
# accumulator at 0x7bff8c never took a single sample. 0 = mains present, no
# fault, which is what an emulated cabinet on a bench should report.
echo 0    > "$R/sys/bus/iio/devices/iio:device0/in_power_input"
: >      "$R/sys/class/gpio/export"
mount -t tmpfs tmpfs "$R/tmp" 2>/dev/null
mount -t tmpfs tmpfs "$R/run" 2>/dev/null
# the i.MX6 VPU library keeps its instance table in /dev/shm/vpu
mkdir -p "$R/dev/shm"
mount -t tmpfs tmpfs "$R/dev/shm"

# On the machine /games, /data and /dump are separate partitions and the game
# checks /proc/mounts for them. Binding each directory onto itself makes it a
# real mount point without disturbing its contents.
for m in games data dump; do mount --bind "$R/$m" "$R/$m"; done

# THE CARD ITSELF, if one was given. The FUSE mount was made outside this
# namespace and so is inherited; binding its title directory into games/ is what
# lets the guest see the assets without a byte being copied. It goes AFTER the
# loop above, because binding it first would put it under a mount that is then
# replaced, and the game would find an empty directory.
if [ -n "$CARD_SRC" ]; then
    mount --bind "$CARD_SRC" "$R/games/$GAME" \
        || { echo "[run] could not bind the card at $CARD_SRC" >&2; exit 1; }
    # THE TEST CARD ENTRY's files (Simon, 2026-11-23): /games/padtest on the card's games
    # partition, beside the title directory, which is all the bind above shows
    if [ -n "$SEL_DIRS" ] && [ -d "$(dirname "$CARD_SRC")/padtest" ]; then
        mkdir -p "$R/games/padtest" \
            && mount --bind "$(dirname "$CARD_SRC")/padtest" "$R/games/padtest" \
            || echo "[run] could not show the TEST CARD entry's files at /games/padtest" >&2
    fi
fi

# real host char devices
for f in null zero urandom random; do mount --bind /dev/$f "$R/dev/$f"; done
# fakes: opening succeeds, ioctls will fail
for f in spidev1.0 i2c-1 ttymxc0 rtc mxc_vpu console tty; do
  mount --bind /dev/null "$R/dev/$f"
done
# The node bus needs a real tty underneath: glibc's tcsetattr reaches the
# kernel through an internal call the shim cannot interpose, and it fails on
# anything that is not a terminal. Traffic itself is still served by the shim,
# which sees the byte count passed to read() and so learns the reply length the
# game expects for each request.
if [ -n "$NODEBUS_PTY" ] && [ -e "$NODEBUS_PTY" ]; then
  mount --bind "$NODEBUS_PTY" "$R/dev/ttymxc1"
else
  mount --bind /dev/null "$R/dev/ttymxc1"
fi

# PAD-2091 OFFLINE INSIDER: a card written with it carries /usr/local/padinsider (padagent, the Home Team, the
# achievement list) and a hooked conagent_monitor, which on the machine starts padagent in place of Stern's
# conagent. This root is the rig's own system and the rig never runs the card's init scripts, so without this
# step the game finds no agent: no Insider, no Home Team at Start (PokeyCat, 2026-12-16). The card's folder comes
# over to /dump/pad_oi and the agent starts in the chroot before the game, its store in /dump/pad_insider as on
# the machine, so progress is kept from run to run. The game opens its agent link only on a machine set up for
# Insider (its store /dev/mmcblk2p1 and the accepted terms /connectivity/EULA); this root has neither, so they
# are made, and taken away again on the next run of a card without Offline Insider.
OI_D=$R/dump/pad_oi
for p in $(pgrep -x padagent 2>/dev/null); do
    [ "$(readlink "/proc/$p/root" 2>/dev/null)" = "$R" ] && kill "$p" 2>/dev/null
done
OI_MADE=$(cat "$OI_D/made" 2>/dev/null)
rm -rf "$OI_D"
if [ -n "${PAD_CARD:-}" ] \
    && python3 "$S/parts.py" --rootfs-file /etc/init.d/conagent_monitor "$PAD_CARD" 2>/dev/null \
        | grep -qF "# PAD-2091 Offline Insider" \
    && python3 "$S/parts.py" --rootfs-dir /usr/local/padinsider "$OI_D" "$PAD_CARD" >/dev/null 2>&1 \
    && [ -s "$OI_D/padinsider/padagent" ]; then
    chmod 755 "$OI_D/padinsider/padagent"
    mkdir -p "$R/dump/log/connectivity" "$R/connectivity"
    printf '%s\n' $OI_MADE > "$OI_D/made"
    [ -e "$R/dev/mmcblk2p1" ] || { : > "$R/dev/mmcblk2p1"; echo /dev/mmcblk2p1 >> "$OI_D/made"; }
    [ -e "$R/connectivity/EULA" ] || { echo accepted > "$R/connectivity/EULA"; echo /connectivity/EULA >> "$OI_D/made"; }
    # PAD-2389: the mode runtime looks for the agent where the machine has it, to say that Insider is offline
    [ -e "$R/usr/local/padinsider" ] || { ln -s /dump/pad_oi/padinsider "$R/usr/local/padinsider"; echo /usr/local/padinsider >> "$OI_D/made"; }
    chroot "$R" /dump/pad_oi/padinsider/padagent -c /dump/pad_oi/padinsider </dev/null >/dev/null 2>&1 &
    echo "[run] Offline Insider: the card's padagent started in place of conagent (log /dump/log/connectivity/padagent.log)"
else
    for f in $OI_MADE; do rm -f "$R$f"; done
fi
# ★ ITEM 90 - THE BOOT SELECTOR RUNS HERE, and exactly here, on a PAD_SELECT
# run: after every mount the game will see (so it draws through the same
# /dump/padgl ring and reads the same /dump/padsw keyboard file the game
# will), and BEFORE `cd "$R"` and the pivot branch - so the PAD_PIVOT path
# (the app's default, root) and the plain chroot path run it identically and
# the two exec lines at the foot of this script stay byte for byte what they
# were. It is an ordinary chroot under binfmt: comm is `codeselect`, which is
# how alive.sh counts it and how watch.sh tells "the menu is up" from "the
# game is up" (both paths give the GAME comm=game).
#
# NO LD_PRELOAD, deliberately. hwshim.so serves the cabinet word out of the
# GAME'S OWN heap switch table, found by a by-shape scan, dereferences
# PAD_NB_OBJS as a game address and hooks the device nodes - none of which is
# a menu program's process shape. The selector reads the keyboard through
# the rig's own channel instead (`--input padsw`: PAD_SW_SHM, mapped to the
# title's switch ids through /dump/tables/$PAD_GAME/switch_list.txt), which
# is what padglhost writes the keys into; the node-bus backend it uses on the
# machine has nothing to talk to in here without the shim.
#
# </dev/null IS LOAD-BEARING: this whole script is bash reading ITS OWN TEXT
# from stdin (`bash -s <<'INNER'`), and a child that reads stdin eats the
# rest of the script. The pivot exec below redirects for the same reason.
#
# THE CHOICE is an index into the menu, written to $PAD_SELECT_CHOICE (one
# line) only on a confirmed or timed-out choice; exit 2 and no file mean no
# choice, and both fall back to the primary OUT LOUD. A non-primary choice
# is a second bind stacked over the card bind at games/$GAME: same
# mountpoint, the chosen image's files win, nothing is unmounted. Then the
# -invert masking below reads the CHOSEN build's boot_display_cmd.
#
# --media /dump/media is the card's media directory (or PAD_SELECT_MEDIA's),
# staged by the outer script; a missing directory or a broken file in it is
# NON-FATAL inside the selector (the menu still draws, the card still boots).
# Audio needs nothing here: PAD_AUDIO_PLAY / PAD_AUDIO_FMT are inherited from
# watch.sh (empty on a PAD_AUDIO=0 run = silent), and the selector writes the
# format file and streams into the FIFO itself, then closes it before exit.
#
# --no-invert, BECAUSE THE MASKING RUNS AFTER THE MENU. The selector's default
# is boot_display's own rule - rotate 180 when /games/data/boot_display_cmd
# says -invert - and on the machine that is right. Here the ITEM 45 block
# below masks that file for the GAME, but only after the selector has run, so
# a title that ships -invert (james_bond_60th_le) drew its menu upside down
# while its game came up the right way round. PAD_DISPLAY_INVERT=1 keeps the
# machine's behaviour for the game, so then the selector is left to auto-detect
# and the two agree either way.
# PAD-1427 PROOF HOOK: PAD_PREGAME=<a script's path inside the rootfs> runs here, in the chroot, before the
# game: it draws through the same GL ring as the game and the selector. Made to photograph the card's own
# boot_display + dprint (the message screen a Send to machine shows) with glshot.sh. The app never sets it.
if [ -n "${PAD_PREGAME:-}" ]; then
    echo "[run] PAD_PREGAME: running $PAD_PREGAME before the game"
    chroot "$R" /bin/sh "$PAD_PREGAME" </dev/null
fi
if [ -n "$SEL_DIRS" ]; then
    rm -f "$R/dump/vidroot"
    rm -f "$R$PAD_SELECT_CHOICE"
    SEL_INV="--no-invert"
    [ "${PAD_DISPLAY_INVERT:-0}" = "1" ] && SEL_INV=""
    # PAD_SELECT_PICK=<image> pins which member a group card boots, FOR PROOF
    # RUNS: a two-boot test has to be able to say which build it expected on
    # the glass. Never written to a card, and the selector refuses it when it
    # is not a member of the card that was confirmed.
    SEL_PICK=""
    case "${PAD_SELECT_PICK:-}" in
        ''|*[!0-9]*) ;;
        *) SEL_PICK="--pick $PAD_SELECT_PICK"
           echo "[select] PAD_SELECT_PICK=$PAD_SELECT_PICK: a group card will boot image $PAD_SELECT_PICK, not a rolled one" ;;
    esac
    # The banner says what the GLASS says. The selector confirms on START and
    # on the ACTION / lockdown-bar button (node 1 bit 2), which is Space at
    # this keyboard, and its own on-screen footer names both - a log that
    # named only "1" sent the person at the PC looking for the wrong key.
    echo "[select] menu up: LEFT/RIGHT flipper (arrows) move, START (1) or ACTION (Space) confirms; auto-boot in ${PAD_SELECT_TIMEOUT:-30} s"
    # A TEST CARD's clips play through the game's own video chain (Simon, 2026-11-22;
    # codeselect/gstclip.c), which here is the PC's decoder behind padgst.so - the
    # video bridge alone, never hwshim (see "NO LD_PRELOAD" above).  The same for a
    # card with the TEST CARD entry (2026-11-23).
    SEL_ENV=""
    if { [ "${PAD_TESTCARD:-0}" = 1 ] || grep -qE '^image=testcard\|' "$R/dump/codeselect.conf" 2>/dev/null; } \
        && [ "${PAD_VID:-0}" = 1 ] && [ -f "$R/lib/padgst.so" ]; then
        SEL_ENV="LD_PRELOAD=/lib/padgst.so"
        echo "[select] test card: clips play through the video host (padgst.so)"
    fi
    # env only when there is something to preload: every other menu run starts as before
    chroot "$R" ${SEL_ENV:+/usr/bin/env $SEL_ENV} $SEL_BIN --conf /dump/codeselect.conf --out "$PAD_SELECT_CHOICE" --input padsw --timeout "${PAD_SELECT_TIMEOUT:-30}" --log /dump/codeselect.log --media /dump/media $SEL_FONT $SEL_INV $SEL_PICK </dev/null
    SEL_RC=$?
    # ★ A KILLED SELECTOR IS A STOP, NOT A CHOICE (item 90, 2026-09-02).
    #
    # This script takes the selector's EXIT STATUS as the answer, so every way
    # of ending a run while the menu is up looked like "the selector failed" -
    # and the answer to that, correctly, is to boot the card anyway. Measured
    # twice on the app's own launch shape: killgame.sh's `pkill -9 -x
    # codeselect` and watch.sh's teardown (the CLOSE THE WINDOW path) both
    # arrived here as exit 137, this script printed "[select] fallback:
    # primary" and exec'd a BRAND NEW guest a moment after the sweep that was
    # meant to end the run. The window-close path leaves it running with
    # nothing left to stop it; the app's Stop reported "still running: 2",
    # STILL NOT CLEAN, and offered to restart WSL over a game it had just
    # started itself.
    #
    # ONLY THE SIGNALS THAT MEAN "SOMEBODY ASKED US TO STOP" abort: HUP (a
    # vanished terminal), INT (Ctrl-C in the watch terminal, which reaches the
    # selector's foreground group before watch.sh's own trap runs), TERM and
    # KILL (every teardown in this rig, and the app's Stop). A selector that
    # DIED - 139 on a segfault, 134 on an abort - or that refused its
    # configuration (2) still falls through to the primary below, because on
    # the real machine the card must always boot: a broken menu must never be
    # the reason a pinball machine will not start.
    case "$SEL_RC" in
        129|130|143|137)
            echo "[select] the selector was killed (exit $SEL_RC): that is a stop," >&2
            echo "[select]   not a choice, so this run ends here instead of booting" >&2
            echo "[select]   the primary." >&2
            exit "$SEL_RC" ;;
    esac
    # PAD-1279: a test card has no game to fall back to; its menu ending (it
    # only does by a fault) is the end of the run.
    if [ "${PAD_TESTCARD:-}" = 1 ]; then
        echo "[select] the test card menu ended (exit $SEL_RC); a test card boots no game" >&2
        exit "$SEL_RC"
    fi
    SEL_CHOICE=$(head -1 "$R$PAD_SELECT_CHOICE" 2>/dev/null | tr -dc '0-9')
    SEL_DIR=""; SEL_IDX=""; SEL_PRIMARY_DIR=""; n=0
    while IFS=$'\t' read -r idx d; do
        [ -n "$idx" ] || continue
        [ "$n" = 0 ] && SEL_PRIMARY_DIR=$d
        [ "$n" = "$SEL_CHOICE" ] && { SEL_IDX=$idx; SEL_DIR=$d; }
        n=$((n + 1))
    done <<< "$SEL_DIRS"
    if [ "$SEL_RC" != 0 ] || [ -z "$SEL_DIR" ]; then
        echo "[select] fallback: primary (selector exit $SEL_RC, choice '${SEL_CHOICE:-none}')"
    elif [ "$SEL_DIR" = "$SEL_PRIMARY_DIR" ]; then
        echo "[select] chose $SEL_CHOICE $SEL_IDX $(basename "$SEL_DIR") - the primary, already in place"
    elif mount --bind "$SEL_DIR" "$R/games/$GAME"; then
        echo "[select] chose $SEL_CHOICE $SEL_IDX $(basename "$SEL_DIR") - bound over /games/$GAME"
        # The video host runs OUTSIDE this namespace and resolves the game's
        # relative clip paths against PAD_VID_ROOT = the primary's directory;
        # it cannot see this bind. dump/vidroot tells it where the chosen
        # image really is (padvidhost.host_root reads it per clip). Removed
        # again by every plain run and by the fallback paths above.
        printf '%s
' "$SEL_DIR" > "$R/dump/vidroot"
        [ "$(basename "$SEL_DIR")" = "$GAME" ] || \
            echo "[select] NOTE: that image's title directory is $(basename "$SEL_DIR"); it runs as /games/$GAME with the primary's tables"
        # ★ ITEM 107 - A TREE THAT STORES FILES AS DELTAS IS REBUILT BEFORE THE
        # GAME SEES IT. On a store card the chosen tree is <store>/imgK/<title>
        # and a delta'd tree carries <store>/imgK/.multiboot/deltas; its own
        # image.bin is a hardlink to the BASE blob (the songs of the image it
        # was derived from), and materialize.py rebuilds the variant into the
        # work directory and binds it over the file the game opens - the same
        # script select.sh runs on the machine with the card's python2.7, here
        # with the host's python3 and a plain directory for the work
        # partition. Never fatal: it exits 0 on every failure and the game
        # plays the base's songs, which is what the machine would do too.
        # $R/dump persists across runs, so the second run of the same variant
        # finds its stamp and copies nothing.
        SEL_TREE=$(dirname "$SEL_DIR"); SEL_SUB=$(basename "$SEL_TREE"); SEL_STORE=$(dirname "$SEL_TREE")
        if [ -f "$SEL_TREE/.multiboot/deltas" ] && [ -d "$SEL_STORE/.blobs" ]; then
            mkdir -p "$R/dump/work"
            echo "[select] image $SEL_CHOICE stores files as deltas: rebuilding them under $R/dump/work"
            python3 "$S/codeselect/materialize.py" --store "$SEL_STORE" --tree "$SEL_SUB" \
                --games "$R/games" --games-title "$GAME" --work "$R/dump/work" \
                --log "$R/dump/materialize.log" </dev/null 2>&1 | sed 's/^/[select] /'
        fi
    else
        echo "[select] fallback: primary (could not bind $SEL_DIR over /games/$GAME)" >&2
        SEL_DIR=""
    fi
    # ★ PAD-226: WHAT BELONGS TO THE IMAGE THAT BOOTS, as the card's select.sh
    # binds it on the machine, keyed by the CARD's index for the chosen device.
    SEL_CARDIDX=""; SEL_SCORES=""; SEL_HISCORES=""
    if [ "$SEL_RC" = 0 ] && [ -n "$SEL_DIR" ] && [ -f "$R/dump/codeselect.cardidx" ]; then
        IFS=$'\t' read -r _tok SEL_CARDIDX SEL_SCORES SEL_HISCORES \
            < <(awk -F'\t' -v t="$SEL_IDX" '$1 == t' "$R/dump/codeselect.cardidx" | head -1)
    fi
    # ★ PAD-1194: HIGH SCORES APART FROM SETTINGS, as the card's select.sh hands them over.
    # BEFORE the store is bound: the table of the store that booted this title last goes to
    # that boot's group (data/nv.hs/<group>/<title>); after it, the group's table goes into
    # the bound store as a new LKRAM generation (the same codeselect, chroot'd, as on the
    # machine). data/nv.hs/last.<title> = '<group>|<store as the guest spells it>'.
    _hs_title=$(basename "${SEL_DIR:-$GAME}"); _hs_own=""
    _hs_sel() { chroot "$R" /usr/local/codeselect/codeselect "$@" </dev/null 2>/dev/null | head -1 | sed 's/^\[select\] //'; }
    if [ -n "$SEL_CARDIDX" ] && [ -f "$R/data/nv.hs/last.$_hs_title" ]; then
        IFS='|' read -r _hg _hp < "$R/data/nv.hs/last.$_hs_title"
        case "$_hg" in ""|.*|*/*|*[!A-Za-z0-9._-]*) _hp="" ;; esac
        case "$_hp" in "/data/nv/$_hs_title"|/data/nv.own/*/"$_hs_title") ;; *) _hp="" ;; esac
        case "$_hp" in */../*) _hp="" ;; esac
        if [ -n "$_hp" ] && [ -d "$R$_hp" ]; then
            mkdir -p "$R/data/nv.hs/$_hg"
            echo "[select] image $SEL_CARDIDX: $(_hs_sel --scores-save --store "$_hp" --to "/data/nv.hs/$_hg/$_hs_title") (group $_hg)"
        fi
    fi
    # ITS OWN CUSTOM MODES: image N's set (or none) instead of the primary's -
    # only when the modes were the card's to decide (nothing the launch brought)
    if [ -n "$SEL_CARDIDX" ] && [ "$SEL_CARDIDX" != 0 ] \
            && [ "${PAD_CARDMODES_OWN:-}" = 1 ] && [ -n "${PAD_CARD:-}" ]; then
        PAD_MODE_SO=$(PAD_MODE_SO= PAD_CARD_IMAGE="$SEL_CARDIDX" bash "$S/modes/cardmodes.sh" "$PAD_CARD" | tail -1)
        _soundlog_so=$(bash "$S/modes/soundlog.sh" | tail -1)    # PAD-1071: and the sound log's
        [ -n "$_soundlog_so" ] && PAD_MODE_SO="$_soundlog_so"
        export PAD_MODE_SO
        [ -f "$S/rig_room.sh" ] && . "$S/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
        room_clear "$R"
        [ -z "${PAD_MODE_SO:-}" ] || room_stage "$R" "$R/dump" "$R/dump/mode.log"
    fi
    # ITS OWN HIGH SCORES: scores=<N>|<name> gives image N its own machine store,
    # seeded once from the shared one and bound over /data/nv/<title>
    case "$SEL_SCORES" in
        ""|.*|*/*|*[!A-Za-z0-9._-]*) ;;
        *)
            _title=$(basename "$SEL_DIR")
            _store="$R/data/nv.own/$SEL_SCORES/$_title"
            if [ ! -d "$_store" ]; then
                mkdir -p "$(dirname "$_store")"
                if [ -d "$R/data/nv/$_title" ]; then
                    cp -a "$R/data/nv/$_title" "$_store" \
                        && echo "[select] image $SEL_CARDIDX: its own machine store, started from a copy of the shared one"
                else
                    mkdir -p "$_store"
                fi
            fi
            mkdir -p "$R/data/nv/$_title"
            # ROOT IS ELEVATION, NOT OWNERSHIP (PAD-182): what a root run makes
            # here goes to whoever owns the rig's data, or a later run as that
            # user could not make a store of its own beside it
            if [ "$(id -u)" = 0 ]; then
                _o=$(stat -c %u:%g "$R/data" 2>/dev/null)
                [ -n "$_o" ] && chown "$_o" "$R/data/nv.own" "$R/data/nv.own/$SEL_SCORES" 2>/dev/null
                [ -n "$_o" ] && [ -z "$(ls -A "$_store" 2>/dev/null)" ] && chown "$_o" "$_store" 2>/dev/null
            fi
            if [ -d "$_store" ] && mount --bind "$_store" "$R/data/nv/$_title"; then
                _hs_own="/data/nv.own/$SEL_SCORES/$_title"
                echo "[select] image $SEL_CARDIDX keeps its own high scores: data/nv.own/$SEL_SCORES/$_title bound over data/nv/$_title"
            else
                echo "[select] image $SEL_CARDIDX: its own machine store could not be bound; it shares the title's" >&2
            fi ;;
    esac
    # ★ PAD-1194 (above): the group's table into the store that boots, and this boot remembered
    if [ -n "$SEL_CARDIDX" ]; then
        case "$SEL_HISCORES" in
            "") rm -f "$R/data/nv.hs/last.$_hs_title" ;;
            .*|*/*|*[!A-Za-z0-9._-]*)
                echo "[select] image $SEL_CARDIDX: bad hiscores group '$SEL_HISCORES': it keeps the table it has" >&2 ;;
            *)
                mkdir -p "$R/data/nv.hs"
                echo "[select] image $SEL_CARDIDX: $(_hs_sel --scores-load --from "/data/nv.hs/$SEL_HISCORES/$_hs_title" --store "/data/nv/$_hs_title") (group $SEL_HISCORES)"
                echo "$SEL_HISCORES|${_hs_own:-/data/nv/$_hs_title}" > "$R/data/nv.hs/last.$_hs_title"
                # ROOT IS ELEVATION, NOT OWNERSHIP (PAD-182), as for the stores above
                if [ "$(id -u)" = 0 ]; then
                    _o=$(stat -c %u:%g "$R/data" 2>/dev/null)
                    [ -n "$_o" ] && chown -R "$_o" "$R/data/nv.hs" 2>/dev/null
                fi ;;
        esac
    fi
    # ★ PAD-307: THE COLOR CORRECTION SET ON THIS MACHINE, as the card's select.sh applies it on
    # the machine. The menu's Settings > Color correction keeps the operator's numbers per image
    # in /data/codeselect.color ($R/data persists across runs here); when the image that boots
    # has a line, the selector writes a copy of its game program with those numbers in the
    # drawing shaders and the copy is bound over /games/$GAME/game. The same program, the same
    # step, the same exit codes as on the machine (0 bind, 1 nothing to do, else as built); a
    # menu that fell back boots image 0, and so does its color.
    SEL_COLIDX=0
    [ "$SEL_RC" = 0 ] && [ -n "$SEL_DIR" ] && SEL_COLIDX=$SEL_CHOICE
    if [ -f "$R/data/codeselect.color" ] && [ -f "$R/dump/codeselect.conf" ] \
            && grep -qE '^[[:space:]]*color_profile[[:space:]]*=' "$R/dump/codeselect.conf"; then
        mkdir -p "$R/dump/padcolor"
        # ROOT IS ELEVATION, NOT OWNERSHIP (PAD-182): the directory goes to whoever owns the
        # rig's dump, so a later run as that user can clear what this one left
        [ "$(id -u)" = 0 ] && chown "$(stat -c %u:%g "$R/dump" 2>/dev/null)" "$R/dump/padcolor" 2>/dev/null
        rm -f "$R/dump/padcolor/$GAME.game"
        _cmsg=$(chroot "$R" /usr/local/codeselect/codeselect --apply-color --conf /dump/codeselect.conf \
                    --image "$SEL_COLIDX" --program "/games/$GAME/game" --to "/dump/padcolor/$GAME.game" \
                    --color-file /data/codeselect.color </dev/null 2>/dev/null)
        _crc=$?
        [ -n "$_cmsg" ] && printf '%s\n' "$_cmsg" | head -1
        if [ "$_crc" = 0 ] && [ -f "$R/dump/padcolor/$GAME.game" ] \
                && mount --bind "$R/dump/padcolor/$GAME.game" "$R/games/$GAME/game"; then
            echo "[select] image $SEL_COLIDX: its game program with the color correction set on this machine, bound over /games/$GAME/game"
        else
            rm -f "$R/dump/padcolor/$GAME.game"
            [ "$_crc" != 0 ] && [ "$_crc" != 1 ] && \
                echo "[select] image $SEL_COLIDX: the color correction could not be applied (exit $_crc): its colors are as built" >&2
            [ "$_crc" = 0 ] && echo "[select] image $SEL_COLIDX: the corrected copy could not be bound: its colors are as built" >&2
        fi
    fi
fi

# ★ PAD-1309 - HOLD BACK TO COME BACK TO THE MENU, AS THE CARD DOES. A multi-boot
# card's game_monitor preloads /usr/local/codeselect/padmenu.so into the game
# (modehook.MENU_HOOK_LINES); this rig execs ./game itself, so it puts the same
# object in front here, ahead of the shim (which answers the cabinet SPI word
# padmenu.so reads). Holding BACK (the coin door's, on the playfield's service
# keys) for the card's back_hold= seconds (3 s unless set) then runs the card's own select.sh --reboot, and the reboot it
# asks for is this rig's: dump/reboot.req, which watch.sh's poll turns into a
# boot of the guest from the menu (restartgame.sh's path). PAD_MENU_BACK=0
# leaves it out.
PAD_MENU_SO=
if [ -n "$SEL_DIRS" ] && [ "${PAD_MENU_BACK:-1}" != 0 ] && [ -f "$R/usr/local/codeselect/padmenu.so" ]; then
    PAD_MENU_SO=/usr/local/codeselect/padmenu.so
    # padmenu.restart: what asked for it, kept (reboot.req is taken the moment it lands)
    export CODESELECT_REBOOT="touch /dump/padmenu.restart /dump/reboot.req"
    # the card's own Hold BACK seconds (back_hold=): the rig's copy of its images.conf
    export PADMENU_CONF=/dump/codeselect.conf
    echo "[select] holding BACK on the coin door (the card's back_hold=, else 3 s) restarts into the menu, as on the card"
fi

# The game's 60 Hz timer starts a new thread for every tick, and qemu loses 27 KB with each one: 1.6 MB a second,
# 6 GB in an hour. padtimer.so uses finished threads again (PAD-2735). PAD_TIMER_THREADS=0: the C library's own way.
PAD_TIMER_SO=
[ -e "$R/lib/padtimer.so" ] && [ "${PAD_TIMER_THREADS:-1}" != 0 ] && PAD_TIMER_SO=/lib/padtimer.so

# PAD-1791: the flight recorder (pad-rec.so, PAD-1787), first in the game's preload list as on a machine PAD
# set up (the card's start line puts it in front). It is what the Machine health page reads live, through
# /run/pad-rec.live in this run's own /run. On when the run has PAD's mode library or the card carries the
# recorder, or with PAD_REC=1; PAD_REC=0 leaves it out. Staged into the run's private /run tmpfs, so no slot
# shares the file and a rebuilt recorder is picked up by the next run.
# PAD-1841: a job that brings its own recorder in PAD_TRACE_SO (a ticket's build) gets that one alone. With this
# checkout's in front of it as well, this one kept the records and the job proved the wrong build.
PAD_REC_SO=
_rec_src="$S/../../pinball_decryptor/resources/remote/pad-rec.so"
case ":${PAD_TRACE_SO:-}:" in
    *pad-rec*) [ "${PAD_REC:-}" = 1 ] || { PAD_REC=0; echo "[rec] PAD_TRACE_SO brings its own flight recorder: this checkout's is left out"; } ;;
esac
if [ "${PAD_REC:-}" != 0 ] && [ -f "$_rec_src" ] \
   && { [ "${PAD_REC:-}" = 1 ] || [ -n "${PAD_MODE_SO:-}" ] || [ -f "$R/usr/local/bin/pad-rec.so" ]; } \
   && cp "$_rec_src" "$R/run/pad-rec.so" 2>/dev/null; then
    PAD_REC_SO=/run/pad-rec.so
    echo "[rec] flight recorder on (/run/pad-rec.so): the Machine health page can follow this game"
fi

# ★ ITEM 45 - THIS TITLE'S PANEL IS BOLTED IN UPSIDE DOWN AND OUR MONITOR IS NOT.
#
# james_bond_60th_le ships an 8-byte /games/data/boot_display_cmd holding exactly
# `-invert`, and its whole picture comes out rotated 180 - measured straight off
# the screen FBO with glshot.sh, so it is the GUEST drawing it that way and not
# the window: win_present() can express only a Y flip, and a Y flip is a mirror,
# not a rotation. The text in a shot reads inverted but never mirrored.
#
# THE FILE IS THE SWITCH, NOT A TITLE LIST, and that is measured both ways:
# godzilla_pro and turtles_pro carry the IDENTICAL `/games/data/boot_display_cmd`
# + `-invert` string block in their own game ELFs, so the code path is generic -
# they simply ship no such file, and their picture is the right way up.
#
# The machine inverts because the LCD is mounted upside down in the cabinet. A
# desktop monitor is not, so the faithful thing on a PC is to let the guest draw
# the right way up. Masking the flag does that AT THE SOURCE, which keeps every
# downstream consumer correct - glshot.sh, the PAD_GL_DUMP frames, video capture,
# save-state thumbnails - where un-rotating in win_present() would fix the window
# alone AND need a rebuild, and a rebuild invalidates every existing save slot
# (item 36a (3)). PAD_DISPLAY_INVERT=1 keeps the machine's own behaviour.
#
# HOW IT IS MASKED, and the shape is deliberate: the guest is shown a data/
# directory with NO boot_display_cmd in it, rather than an empty one. That is
# the exact state the two control titles are in - godzilla_pro and turtles_pro
# ship a data/ holding only READMEs - so the guest lands in a configuration
# that is known to work on this rig rather than in a novel one. An empty file
# is a third state nobody has ever booted, and the first attempt here used one:
# the game read it, its threads returned, and it exited cleanly four frames in.
#
# AFTER THE SELECTOR (item 90), so it masks the file of the image that was
# CHOSEN; it used to sit above the device binds, and only the order moved.
BDC="$R/games/data/boot_display_cmd"
if [ "${PAD_DISPLAY_INVERT:-0}" != "1" ] && [ -s "$BDC" ] && grep -qa -- '-invert' "$BDC"; then
    NOINV="$R/dump/data_noinvert"
    rm -rf "$NOINV"
    # cp -r, NOT cp -a: -a preserves ownership, the card's files are root's,
    # and a non-root run therefore fails the whole copy on a permission it does
    # not need. The guest only ever reads these.
    if cp -rL "$R/games/$GAME/data" "$NOINV" 2>/dev/null &&
       chmod -R u+rwX "$NOINV" 2>/dev/null &&
       rm -f "$NOINV/boot_display_cmd" &&
       mount --bind "$NOINV" "$R/games/$GAME/data"; then
        echo "[run] display: this title asks the panel for -invert (its LCD is"
        echo "[run]   mounted upside down); masked, so the picture comes up the"
        echo "[run]   right way up here. PAD_DISPLAY_INVERT=1 keeps the machine's."
    else
        echo "[run] display: could not mask $BDC - expect an upside-down picture" >&2
    fi
fi

# ★ ITEM 127 - A FILE THE CARD NEVER HAD (a mode's own clip), THROUGH THE SET.
#
# A bind needs a target, so the loop below can only lay a set file over a file the card
# already has. A mode's clip is a NEW file inside the title (the video bank names
# scene.assets/<dir>/<n>.asset past the last stock one), and the Modes tab's Try it
# lists such files in `overrides.new`. Each one's deepest directory the card DOES have
# gets a READ-ONLY OVERLAY here - the set's copy of that directory over the card's - so
# the new file appears beside the stock ones and nothing else changes. Measured under
# WSL before it went in: `unshare -rm` overlays a directory of a fuse2fs mount (the
# card), the new file reads back, the stock files still read, and a write is refused.
#
# AN OVERLAY THAT FAILS IS LOGGED, NOT FATAL: the game still boots with every edit the
# binds apply, and a clip that is not there is one pm_clip reports as NOT played. The
# video host (padvidhost.py) runs OUTSIDE this namespace and cannot see the overlay or
# the binds; the PAD-103 block below clears dump/vidoverride on every run and publishes
# the set's title directory once the binds are on (PAD-170), and a new clip is served
# from there like a replaced one.
ovl_tried="|"
ovl_miss=""
if [ -n "$OVERRIDE_SRC" ] && [ -f "$OVERRIDE_SRC/overrides.new" ]; then
    for rel in $(tr -d '\r' < "$OVERRIDE_SRC/overrides.new" | grep -v '^#' | LC_ALL=C sort -u); do
        [ -f "$OVERRIDE_SRC/$rel" ] || continue
        [ -e "$R/games/$rel" ] && continue
        ovl_dir=$(dirname "$rel")
        while [ "$ovl_dir" != . ] && [ ! -d "$R/games/$ovl_dir" ]; do
            ovl_dir=$(dirname "$ovl_dir")
        done
        [ "$ovl_dir" != . ] || continue
        case "$ovl_tried" in *"|$ovl_dir|"*) continue ;; esac
        ovl_tried="$ovl_tried$ovl_dir|"
        if mount -t overlay overlay -o "lowerdir=$OVERRIDE_SRC/$ovl_dir:$R/games/$ovl_dir" \
                "$R/games/$ovl_dir"; then
            echo "[run] new files: overlaid /games/$ovl_dir (read-only, the set's files over the card's)"
        else
            echo "[run] new files: could not overlay /games/$ovl_dir - the new files in it are" >&2
            echo "[run]   missing from this run (the rest of the set still applies)" >&2
        fi
    done
    for rel in $(tr -d '\r' < "$OVERRIDE_SRC/overrides.new" | grep -v '^#'); do
        [ -e "$R/games/$rel" ] || ovl_miss="$ovl_miss $rel"
    done
    [ -z "$ovl_miss" ] || echo "[run] new files NOT in this run:$ovl_miss" >&2
fi

# ★ PAD-103 - YOUR EDITS, ON TOP OF THE CARD, WITHOUT A REBUILD.
#
# One bind per file, over the card's own copy. It goes HERE, last of the
# games/ mounts, for a reason: the -invert mask above replaces the whole of
# games/<title>/data with a copy, so an override under data/ bound before it
# would be hidden by that copy - and an edit the run silently does not apply is
# the one outcome this feature must not have.
#
# The set MIRRORS THE GAMES PARTITION, not the title directory, because a sound
# edit also rewrites /spk/index/<title>.sidx, which sits BESIDE the title. Each
# relative path is therefore bound at $R/games/<rel>, which is where both live.
#
# A TARGET THAT IS NOT THERE IS A HARD ERROR, not a skip. It means the set was
# built from a different card than the one being booted (or a title that does
# not carry that file), and going ahead would run a card that is part one build
# and part another.
#
# ...EXCEPT FOR A FILE THAT IS NOT PART OF WHAT THIS RUN MOUNTS, and that turned
# out to be every card run there has ever been (PAD-133). A CARD RUN DOES NOT
# MOUNT THE GAMES PARTITION: cardmount.sh puts it on a FUSE mount outside this
# namespace and prints the TITLE directory, and only that directory is bound in
# (`mount --bind "$CARD_SRC" "$R/games/$GAME"` above). So nothing that sits
# BESIDE the title has anywhere to land - and /spk/index/<title>.sidx, the
# SD-validation record, is in EVERY set, because the .sidx refresh and the
# validator bypass run on every write, whatever the user edited. The `exit 1`
# below is therefore where every card run of this feature ended: the renderer
# window was already open, the guest never started, and what the user saw was a
# black screen with their own edit named in the log above it. It worked on the
# desk it was written on for one reason - that rootfs has titles extracted into
# games/ by hand, so it has a games/spk/index to bind onto.
#
# A file outside the booted title's directory is therefore REPORTED AND SKIPPED
# rather than failing the run. Nothing in the emulator reads it: the game's own
# validator is the only thing that ever does, and the same set's firmware patch
# is what turns that off. A file INSIDE the title's directory is still the hard
# error above, and so is one under a title tree that is not the one booting (a
# set built for another card) - those ARE the user's edits, and running without
# them is the outcome this feature must not have. Nor may a set be ALL skips:
# that would be the stock card, run while the tab says it is testing edits.
#
# AND THE VIDEO HOST IS TOLD (PAD-170). It decodes clips OUTSIDE this
# namespace, off the card mount, so none of these binds reach it: every
# replaced video played the stock clip while replaced sounds and pictures
# worked. dump/vidoverride names the staged set's title directory once the
# binds are on (padvidhost.override_root reads it per clip), and it goes
# first thing so a run with no set, or one that fails here, leaves none.
rm -f "$R/dump/vidoverride"
if [ -n "$OVERRIDE_SRC" ]; then
    ovr_n=0
    ovr_bad=""
    ovr_skip=""
    OLDIFS=$IFS; IFS=$'\n'
    for rel in $(cd "$OVERRIDE_SRC" && find . -type f ! -name overrides.json \
                                            ! -name overrides.delta \
                                            ! -name overrides.new \
                                            -printf '%P\n' | LC_ALL=C sort); do
        if [ ! -f "$R/games/$rel" ]; then
            # Item 127: a NEW file whose overlay failed is reported above, not fatal.
            case " $ovl_miss " in *" $rel "*) continue ;; esac
            # Is this a file of a TITLE, or one that lives beside one? A title
            # directory is the one carrying that title's own `game` ELF or its
            # `image.bin` sound bank, and a set names exactly one title; any
            # other name at the top of the path is a part of the games
            # partition that a card or folder run does not mount.
            ovr_top=${rel%%/*}
            if [ "$ovr_top" = "$GAME" ] \
                    || [ -e "$OVERRIDE_SRC/$ovr_top/game" ] \
                    || [ -e "$OVERRIDE_SRC/$ovr_top/image.bin" ]; then
                ovr_bad="$rel"; break
            fi
            ovr_skip="$ovr_skip $rel"
            continue
        fi
        mount --bind "$OVERRIDE_SRC/$rel" "$R/games/$rel" || { ovr_bad="$rel"; break; }
        ovr_n=$(( ovr_n + 1 ))
    done
    IFS=$OLDIFS
    if [ -n "$ovr_bad" ]; then
        echo "[run] your edits: could not apply $ovr_bad" >&2
        echo "[run]   the card being booted does not have that file, so this" >&2
        echo "[run]   override set was built from a different card. Rebuild it" >&2
        echo "[run]   against this one." >&2
        exit 1
    fi
    if [ "$ovr_n" = 0 ]; then
        echo "[run] your edits: nothing in this set belongs to the title being" >&2
        echo "[run]   booted -$ovr_skip" >&2
        echo "[run]   so the run would be the stock card while the app says it" >&2
        echo "[run]   is testing your edits. Rebuild the set against this card." >&2
        exit 1
    fi
    echo "[run] your edits: $ovr_n file(s) applied on top of the card (nothing"
    echo "[run]   was rebuilt and the card image itself is untouched)"
    if [ -d "$OVERRIDE_SRC/$GAME" ]; then
        printf '%s\n' "$OVERRIDE_SRC/$GAME" > "$R/dump/vidoverride"
    fi
    if [ -n "$ovr_skip" ]; then
        echo "[run]   not applied, and not needed here:$ovr_skip"
        echo "[run]   those sit beside the title on the card (the SD-validation"
        echo "[run]   record the machine checks), and a card run mounts the"
        echo "[run]   title's own directory and nothing else. Every edit you"
        echo "[run]   made is in the $ovr_n file(s) above."
    fi
fi

# PAD-1448: a card (or a Try it stage) that adds cabinet lights is a cabinet with a Cabinet Lights board fitted -
# node 2, which the node census silences on a title that names nothing on it. Answer it, as the fitted board would,
# so the game registers it and lights what addcab.cfg added (the runtime reads that file from /dump on a rig).
if [ -f "$R/dump/addcab.cfg" ] && [ -n "${PAD_NB_SILENT:-}" ]; then
    _nb_s=$(printf '%s
' $(printf '%s' "$PAD_NB_SILENT" | tr ',' ' ') | grep -vx 2 | paste -sd, -)
    [ "$_nb_s" != "$PAD_NB_SILENT" ] && echo "[watch] addcab.cfg: node 2 (Cabinet Lights) answers - the card adds lights on it"
    export PAD_NB_SILENT="$_nb_s"
fi
cd "$R"
if [ -n "$PIVOT" ]; then
    # THE CHECKPOINTABLE EXEC (item 13). Three steps, each measured on the
    # criuladder.sh rungs:
    #  1. close the stray /dev/ptmx fds (3..63) every wsl.exe descendant
    #     inherits (7 and 10) - criu refuses any process holding them. stdio
    #     (0,1,2) is pointed inside the container in step 3.
    #  2. pivot so the guest's root IS the mount-namespace root (chroot's root is
    #     not, which is why chroot cannot be dumped), then drop the whole host
    #     tree with one lazy umount so it is not a checkpoint liability.
    #  3. exec qemu explicitly. LD_PRELOAD and the PAD_* the shim reads are
    #     inherited from watch.sh and propagated to the guest, same as binfmt.
    for fd in $(seq 3 63); do eval "exec $fd>&-" 2>/dev/null; done
    mkdir -p oldroot
    # A PIVOT THAT FAILS COSTS THE FEATURE, NOT THE RUN. This line used to
    # `exit 1`, and everything above it - the namespace, every mount, the card -
    # was already built and correct: the ordinary chroot boot at the foot of
    # this script would have run perfectly from here. Losing it too is the fault
    # this rig has now been told about twice in two releases, and the second
    # time the missing program was one no gate could have named in advance. So
    # the answer to a pivot that will not happen is the boot we have always
    # done, said out loud. Save states are what it costs, and only for this run.
    if $PIVOTROOT . oldroot; then
        cd /
        /busybox umount -l /oldroot
        cd "/games/$GAME" || exit 1
        export LD_PRELOAD=${PAD_REC_SO:+$PAD_REC_SO:}${PAD_TIMER_SO:+$PAD_TIMER_SO:}${PAD_TRACE_SO:+$PAD_TRACE_SO:}${PAD_MENU_SO:+$PAD_MENU_SO:}${PAD_MODE_SO:+$PAD_MODE_SO:}/lib/hwshim.so PAD_AUDIO_OUT=/dump/audio.raw PAD_SEGV_REPORT=${PAD_SEGV_REPORT:-1}
        # stdio has to point INSIDE the container. The caller's stdout is a file
        # on a host mount ($HOME/gzwatch.log for watch.sh), and that mount leaves
        # the namespace with the pivot - criu then refuses fd 1 ("Can't lookup
        # mount for fd=1"). Reopen all three onto the rootfs's own mounts AFTER
        # the pivot, so every fd belongs to a mount that stays. The host reads
        # the same bytes at $ROOT/dump/game.out, so nothing is lost - but a
        # PAD_PIVOT run's log is THERE, not on the caller's stdout, which
        # watch.sh must follow when it learns to launch pivot runs.
        # /.padqemu/game IS qemu (see the copy above) - named so comm stays
        # "game"; /games/$GAME/game is the real ELF it runs.
        # PAD_QEMU_GDB=<port>: hand THIS process, and only this one, to
        # qemu's gdbstub. Setting QEMU_GDB in the environment instead catches
        # whichever ARM helper the rig happens to run first.
        [ -n "${PAD_QEMU_GDB:-}" ] && export QEMU_GDB="$PAD_QEMU_GDB"
        exec /.padqemu/game ./game </dev/null >/dump/game.out 2>&1
    fi
    # Nothing was consumed by the attempt: the mounts are still the ones the
    # chroot below wants, the cwd is still the rootfs, and the empty oldroot
    # goes rather than being left inside it looking like part of the guest.
    rmdir oldroot 2>/dev/null
    echo "[run] pivot_root failed, so this run cannot be checkpointed:" >&2
    echo "[run]   save states are off. Starting the ordinary way -" >&2
    echo "[run]   nothing else about the run changes." >&2
fi
# LD_PRELOAD is applied to the game alone: the busybox tools in this rootfs do
# not link libdl and fail to start with the shim forced on them.
exec chroot "$R" /bin/sh -c \
  "cd /games/$GAME && LD_PRELOAD=${PAD_REC_SO:+$PAD_REC_SO:}${PAD_TIMER_SO:+$PAD_TIMER_SO:}${PAD_TRACE_SO:+$PAD_TRACE_SO:}${PAD_MENU_SO:+$PAD_MENU_SO:}${PAD_MODE_SO:+$PAD_MODE_SO:}/lib/hwshim.so PAD_AUDIO_OUT=/dump/audio.raw PAD_SEGV_REPORT=${PAD_SEGV_REPORT:-1} exec ./game"
INNER
