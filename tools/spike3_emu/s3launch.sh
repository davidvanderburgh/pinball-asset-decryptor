#!/bin/bash
# s3launch.sh - the Emulate tab's one door into the Spike 3 rig (PAD-1090).
#
#   s3launch.sh --check                     can this PC run a Spike 3 card?
#   s3launch.sh --setup                     install what --check found missing
#   s3launch.sh CARD.raw SLOT MINUTES [--audio] [--keyfile PADKEYS.json]
#                                           put the card in the store if it is
#                                           not there yet, then run it in a
#                                           window on rig slot SLOT
#   s3launch.sh --stop SLOT                 end that slot's run
#   ... --restore GAME/NAME                 (with the run) start from that save
#                                           state instead of booting (PAD-1147)
#   ... --mode-so SO --mode-files DIR      (with the run) Try it: preload a mode
#                                           build into the game (PAD-1272)
#   ... --screen-glsl FILE                  (with the run) draw the window through
#                                           the Machine screen (PAD-408, PAD-2149)
#   ... --walk-setup                        (with the run) press Guided Setup away by
#                                           itself, nobody being asked to (PAD-2289)
#   s3launch.sh --see SLOT press|plunge|log NAME   See it in the game's presses
#                                           and log reader (../see_over_game.sh)
#   s3launch.sh --load SLOT NAME            load save state NAME into the run
#                                           on rig slot SLOT
#   s3launch.sh --watch SLOT                which blocks of a Blocks mode run, pause and step
#   s3launch.sh --live SLOT ACT ...         a changed Blocks mode into the running game (s3live.py)
#   s3launch.sh --room SLOT                 the moments of the game, for the app's drawn room (PAD-2616)
#   s3launch.sh --bot SLOT                  the bot that plays a Blocks mode (PAD-2579)
#   s3launch.sh --pad SLOT                  play the running game with a controller (PAD-2528)
#   s3launch.sh --slots list|label|delete ...   the Spike 3 save states
#                                           (Spike 2's slots.sh, on these)
#
# Runs as ROOT (the tab calls it through rig_cmd_root, `wsl -u root`):
# s3run.sh's overlay mounts and namespaces need it, and the store lives under
# /var/lib/pad-s3. Nothing here needs a special kernel or a patched qemu: a
# stock WSL and the user's OWN OTP key: --keyfile (the padkeys.json the
# Extract tab's Spike 3 unlock saved), else padkeys.json beside the card. The
# key is used once per card, to decrypt it into the store; never stored here.
#
# Every line the tab acts on starts with a fixed token:
#   s3check: ok | s3check: missing - <what>  (+ s3setup: <the fix>)
#   s3launch: <step>                        progress, for the tab's log
#   s3launch: failed - <why>                the run did not start
# s3run.sh's own [s3run] lines follow once the game starts.
set -u
S=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
H=${PAD_S3_HOME:-/var/lib/pad-s3}
B=${PAD_S3_BUILD:-$H/build}
KMOD=${PAD_S3_KMOD:-$H}
. "$S/../spike2_emu/prebuilt.sh"

# What a stock PC needs, by the package that brings it (Ubuntu/Debian names -
# the WSL distro PAD installs, and the Linux desktops it supports). The rig's
# own binaries are not a requirement here: they ship built, and s3build.sh puts
# them in place after the first card is in the store (or compiles a changed one).
PKG_FOR=(
    "python3:python3" "ffmpeg:ffmpeg"
    "unshare:util-linux" "script:bsdutils" "apt-get:apt"
)
# What only a COMPILE needs. The rig's programs ship built (PAD-2706), so these are asked for
# only where a shipped group cannot be used (s3build.sh makes the same choice): the renderer on
# another processor or an older Linux, or sources changed since the last build_prebuilt.sh.
PKG_FOR_GUEST=("gcc:gcc" "curl:curl" "xz:xz-utils" "aarch64-linux-gnu-as:binutils-aarch64-linux-gnu")
PKG_FOR_HOST=("gcc:gcc")
# cryptography: the card store decrypts in user space (s3read.py), so dm-crypt
# and cryptsetup are not needed
PYMOD_FOR=("numpy:python3-numpy" "PIL:python3-pil" "cryptography:python3-cryptography")

missing_pkgs() {
    local pk=() kv t m tools=("${PKG_FOR[@]}")
    if ! pad_prebuilt_ok "$S/prebuilt" guest; then tools+=("${PKG_FOR_GUEST[@]}")
    elif ! pad_prebuilt_ok "$S/prebuilt" glhost; then tools+=("${PKG_FOR_HOST[@]}")
    fi
    for kv in "${tools[@]}"; do
        t=${kv%%:*}; command -v "$t" >/dev/null || pk+=("${kv#*:}")
    done
    for kv in "${PYMOD_FOR[@]}"; do
        m=${kv%%:*}; python3 -c "import $m" 2>/dev/null || pk+=("${kv#*:}")
    done
    # the game is aarch64: binfmt runs it through qemu-user, and inside a
    # chroot only a FIXED (F) registration can still find the interpreter.
    # An aarch64 host (an Apple silicon Mac's container, PAD-2186) runs it
    # natively and needs neither.
    [ "$(uname -m)" = aarch64 ] ||
        grep -qs '^flags:.*F' /proc/sys/fs/binfmt_misc/qemu-aarch64 || pk+=(qemu-user-static binfmt-support)
    [ ${#pk[@]} -gt 0 ] && echo "${pk[*]}"
}

check() {
    local miss=() pk
    [ "$(id -u)" = 0 ] || miss+=("root (run through wsl -u root)")
    pk=$(missing_pkgs)
    [ -n "$pk" ] && miss+=("packages: $pk")
    if [ ${#miss[@]} -eq 0 ]; then
        echo "s3check: ok"
        return 0
    fi
    local IFS=';'
    echo "s3check: missing - ${miss[*]}"
    [ -n "$pk" ] && echo "s3setup: apt-get install $pk"
    return 1
}

setup() {
    local pk
    pk=$(missing_pkgs)
    if [ -n "$pk" ]; then
        echo "s3launch: installing $pk"
        DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 update -qq && \
        DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -qq $pk 2>&1 | tail -3 | sed 's/^/s3launch:   /'
    fi
    # binfmt-support registers qemu-aarch64 without F on some releases
    if [ "$(uname -m)" != aarch64 ] && ! grep -qs '^flags:.*F' /proc/sys/fs/binfmt_misc/qemu-aarch64 && [ -x /usr/bin/qemu-aarch64-static ]; then
        [ -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ] && echo -1 > /proc/sys/fs/binfmt_misc/qemu-aarch64
        echo ':qemu-aarch64:M::\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/usr/bin/qemu-aarch64-static:POCF' \
            > /proc/sys/fs/binfmt_misc/register 2>/dev/null && echo "s3launch: registered qemu-aarch64 (binfmt, F)"
    fi
    modprobe dm_crypt 2>/dev/null
    # SAVE STATES (PAD-1147) need a static busybox and criu, as Spike 2's do.
    # Best effort and never a reason to refuse the run: without them every
    # card still plays and s3run.sh says save states are off and why.
    if ! [ -x /bin/busybox ] || ! dpkg -s busybox-static >/dev/null 2>&1; then
        DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -qq busybox-static \
            >/dev/null 2>&1 && echo "s3launch: installed busybox-static (save states)"
    fi
    if ! [ -x "$( . "$S/../spike2_emu/padpath.sh" 2>/dev/null; pad_criu 2>/dev/null)" ]; then
        echo "s3launch: building criu for save states (once, a few minutes)"
        bash "$S/../spike2_emu/getcriu.sh" 2>&1 | tail -2 | sed 's/^/s3launch:   /'
    fi
    check
}

build_ok() {
    local f
    for f in libGLESv2.so.2 libEGL.so.1 s3kms.so s3alsa.so s3dev.so s3speed.so s3vid.so pad_nosync.so padglhost; do
        [ -e "$B/$f" ] || return 1
    done
    # built from these sources? (s3build.sh --sum: an app update that changed
    # glbridge.c or a rig source rebuilds once, instead of running the old one)
    [ "$(cat "$B/.srcsum" 2>/dev/null)" = "$(bash "$S/s3build.sh" --sum)" ]
}

case "${1:-}" in
    --check)
        check
        exit $?
        ;;
    --setup)
        setup
        exit $?
        ;;
    --stop)
        SLOT=${2:?usage: s3launch.sh --stop SLOT}
        # PAD-2663: a first start still unlocking its card has no s3run.sh yet. Left alone it finished in
        # seconds and put its game up after the Stop
        if pkill -TERM -f "s3store.py build --tag pad-s3-unlock-$SLOT "; then
            for i in $(seq 1 50); do pgrep -f "s3store.py build --tag pad-s3-unlock-$SLOT " >/dev/null || break; sleep 0.2; done
            echo "s3launch: stopped the unlock for slot $SLOT"
        fi
        # s3run.sh kills its own namespace and helpers on TERM
        if pkill -TERM -f "s3run.sh .* --slot $SLOT( |\$)"; then
            for i in $(seq 1 50); do pgrep -f "s3run.sh .* --slot $SLOT( |\$)" >/dev/null || break; sleep 0.2; done
            echo "s3launch: stopped slot $SLOT"
        else
            echo "s3launch: slot $SLOT was not running"
        fi
        # and whatever a run left behind in that slot (a run killed from
        # outside, or one from before a fix): the Emulate tab counts any of
        # them as a run still up, and Start turned into Stop (PAD-1090)
        SD=/var/tmp/pad-s3/slot$SLOT
        # BY THE SLOT'S DIRECTORY, not by a list of names: every helper of a
        # run names its slot dir (or its slot) on its command line, and the
        # list missed one - the sound player's padrelay.py, which carries the
        # run's PAD_SLOT, so the tab's status poll still counted a run
        left=$(pgrep -f "$SD/|s3press.py (auto|watch)guide $SLOT( |$)|s3keys.py $SLOT( |\$)" | grep -vc "^$$\$")
        pkill -TERM -f "$SD/|s3press.py (auto|watch)guide $SLOT( |$)|s3keys.py $SLOT( |\$)" 2>/dev/null
        sleep 0.5
        pkill -9 -f "$SD/|s3press.py (auto|watch)guide $SLOT( |$)|s3keys.py $SLOT( |\$)" 2>/dev/null
        [ "${left:-0}" -gt 0 ] && echo "s3launch: cleared $left leftover helper(s) in slot $SLOT"
        rm -f "$SD/dump/padled"
        # PAD-1705: a run killed from outside never reached its own end: clear its scratch here
        # (game state kept) once nothing is left on the slot
        if ! pgrep -f "s3run.sh .* --slot $SLOT( |\$)" >/dev/null \
                && flock -n /var/tmp/pad-s3/.lock/slot$SLOT true 2>/dev/null; then
            bash "$S/s3slot.sh" trim "$SLOT"
        fi
        # and its pill on the rig board (PAD-1341), at once rather than at
        # the beater's next look
        [ -f "$S/../rigboard.sh" ] && { . "$S/../rigboard.sh"; rigboard_clear spike3 "$SLOT"; }
        exit 0
        ;;
    --load)
        exec bash "$S/s3state.sh" load "${2:?usage: s3launch.sh --load SLOT NAME}" "${3:?}"
        ;;
    --see)
        PAD_SLOT=${2:?usage: s3launch.sh --see SLOT ACT} exec bash "$S/../see_over_game.sh" spike3 "${@:3}"
        ;;
    --live)
        shift
        exec python3 "$S/s3live.py" "$@"
        ;;
    --watch)
        exec python3 "$S/blkwatch.py" "${2:?usage: s3launch.sh --watch SLOT}"
        ;;
    --room)
        exec bash "$S/roomwatch.sh" "${2:?usage: s3launch.sh --room SLOT}"
        ;;
    --bot)
        exec python3 -u "$S/modebot.py" "${2:?usage: s3launch.sh --bot SLOT}"
        ;;
    --pad)
        # the env the playfield window gets (s3run.sh), so padjoy.py reads this slot's blocks and tables
        SLOT=${2:?usage: s3launch.sh --pad SLOT}; SD=/var/tmp/pad-s3/slot$SLOT
        exec env PAD_SLOT="$SLOT" PAD_ROOT="$SD" PAD_TABLES="$SD/tables" PAD_LOGDIR="$SD" PAD_GAME=game \
            python3 -u "$S/../spike2_emu/padjoy.py"
        ;;
    --cabrec)
        # PAD-2643: record this run's cabinet lights: --cabrec SLOT OUT SECONDS PERIOD MAP (cabrec.py has the rest)
        SLOT=${2:?usage: s3launch.sh --cabrec SLOT OUT SECONDS PERIOD MAP}
        exec python3 "$S/../spike2_emu/cabrec.py" "/var/tmp/pad-s3/slot$SLOT/dump/padled" "${@:3}"
        ;;
    --menushot)
        # PAD-2627: a picture of the game's own service menu: --menushot CARD SLOT OUT PAGE ROW ... (s3menushot.sh)
        exec bash "$S/s3menushot.sh" "${@:2}"
        ;;
    --slots)
        shift
        PAD_S3_SAVES_LIST=1 exec bash "$S/../spike2_emu/slots.sh" "$@"
        ;;
    ""|-*)
        sed -n 2,32p "$0"
        exit 2
        ;;
esac

CARD=$1; SLOT=${2:?usage: s3launch.sh CARD.raw SLOT MINUTES [--audio] [--keyfile F]}; MIN=${3:-30}
shift 3 2>/dev/null || shift $#
AUDIO=0; RESTORE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --audio) AUDIO=1 ;;
        --restore) RESTORE=${2:-}; shift ;;
        --keyfile) export PAD_SPIKE3_KEYFILE=${2:-}; shift ;;
        # the Emulate tab's volume / Mute file (a Windows path): the sound
        # player follows it live, as on Spike 2 (playaudio.sh's win sink)
        --audio-ctl) export PAD_AUDIO_CTL=${2:-}; shift ;;
        # PAD-1272: Try it - a mode build's runtime and its files (game.port, mode.cfg ...),
        # s3run.sh's PAD_S3_MODE_SO / PAD_S3_MODE_FILES (both Linux paths)
        --mode-so) export PAD_S3_MODE_SO=${2:-}; shift ;;
        --mode-files) export PAD_S3_MODE_FILES=${2:-}; shift ;;
        # PAD-2754: the Sound and video log's stage (mode.so + game.port), a Linux path: s3run.sh's PAD_S3_SOUNDLOG
        --soundlog) export PAD_S3_SOUNDLOG=${2:-}; shift ;;
        --walk-setup) export PAD_S3_AUTOGUIDE=walk ;;
        --no-rewind) export PAD_REWIND=0 ;;   # PAD-2735: the tab's Rewind tick is off
        # PAD-2149: the Machine screen's GLSL (a Linux path), padglhost's PAD_SCREEN_GLSL
        --screen-glsl) export PAD_SCREEN_GLSL=${2:-}; shift ;;
    esac
    shift
done
NOKEY="the card could not be decrypted: unlock it once with YOUR card's OTP key (Extract tab, Spike 3 unlock), or put padkeys.json beside the card image"
check >/dev/null || { echo "s3launch: failed - $(check | sed 's/^s3check: //')"; exit 1; }
[ -f "$CARD" ] || { echo "s3launch: failed - no such card image: $CARD"; exit 1; }
if ! python3 "$S/s3store.py" path "$CARD" >/dev/null 2>&1; then
    echo "s3launch: decrypting the card into the Spike 3 store (once per card; a few minutes)"
    # the tag is how --stop finds this slot's unlock
    python3 "$S/s3store.py" build --tag "pad-s3-unlock-$SLOT" "$CARD" 2>&1 | sed -u 's/^/s3launch:   /'
    case ${PIPESTATUS[0]} in
        143) echo "s3launch: stopped while unlocking the card"; exit 1 ;;
        5) echo "s3launch: failed - this PC ran out of memory while unlocking the card: close some programs and start again"; exit 1 ;;
    esac
    python3 "$S/s3store.py" path "$CARD" >/dev/null 2>&1 || {
        echo "s3launch: failed - $NOKEY"; exit 1; }
fi
if ! build_ok; then
    echo "s3launch: putting the Spike 3 rig in place (once per app update)"
    if ! bash "$S/s3build.sh" "$B" 2>&1 | sed -u 's/^/s3launch:   /'; then
        echo "s3launch: failed - the Spike 3 rig did not build"; exit 1
    fi
    build_ok || { echo "s3launch: failed - the Spike 3 rig did not build"; exit 1; }
fi
RARGS=()
if [ -n "$RESTORE" ]; then
    LD=/var/tmp/pad-s3/slot$SLOT.load
    echo "s3launch: unpacking save state $RESTORE"
    bash "$S/s3state.sh" unpack "$RESTORE" "$LD" || {
        echo "s3launch: failed - save state $RESTORE could not be read"; exit 1; }
    RARGS=(--restore "$LD")
fi
echo "s3launch: starting slot $SLOT for $MIN min$( [ $AUDIO = 1 ] && echo ', with sound')"
# PAD-2381: the app's own starts may skip the boot (s3warm.py); PAD_WARM=0 never does
export PAD_WARM=${PAD_WARM:-1}
PAD_S3_AUDIO=$AUDIO exec bash "$S/s3run.sh" "$CARD" --slot "$SLOT" --secs $((MIN * 60)) --window ${RARGS[@]+"${RARGS[@]}"}
