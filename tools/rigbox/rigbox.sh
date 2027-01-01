#!/bin/bash
# rigbox.sh - run the American Pinball, Barrels of Fun, Chicago Gaming, Dutch
# Pinball, Pedretti, Pinball 2000, Pinball Brothers and Stern Spike 1 rigs in a
# container: the macOS route (PAD-2501, PAD-2592).
#
#   rigbox.sh <rig> watch.sh <file>...   start the maker's box and the game in
#                                        it; returns once the game is up, as
#                                        watch.sh does on Windows
#   rigbox.sh <rig> status.sh | stop.sh | cancel.sh | ctl.sh ... | cache.sh ...
#   rigbox.sh <rig> playfield <args>     the rig's playfield / switch window,
#                                        on the box's screen
#   rigbox.sh spike1 start.sh <card>     Spike 1's name for watch.sh
#   rigbox.sh spike1 s1io.py             its files, over stdin and stdout
#   rigbox.sh <rig> --build              (re)build the image
#   rigbox.sh <rig> --shell              a root shell in the running box
#
#   <rig> is ap, bof, cgc, cgcpf, dp, p2k, pb, pbio, pedretti or spike1: the folder tools/<rig>_emu.
#
# The app runs every rig script through this on a Mac (webui/macbox.py), with
# the settings it would give watch.sh in the environment; this forwards the
# ones the rigs read. The shape is Spooky's (tools/spooky_emu/docker/
# spkbox.sh): an idle box that every script is a `docker exec` into, removed by
# Stop and Cancel. What the box looks like inside is entrypoint.sh's business.
#
# A BOX PER MAKER, so two makers' tabs can run at once as they do on Windows:
# its own name, volume (/var/tmp, the unpacked games) and ports. Neither 5900
# (the Mac's own screen, PAD-2189), 5901 (Spooky) nor 5902 (Stern) is taken.
#
# THE GAME FILES' FOLDERS ARE MOUNTED READ ONLY: they are often the only copy
# someone has.
#
# This runs under macOS's bash 3.2: no associative arrays, and an empty array
# is "${a[@]+"${a[@]}"}".
set -u

RIGNAME=${1:-}
SCRIPT=${2:-}
[ $# -ge 2 ] && shift 2 || { echo "usage: rigbox.sh <rig> <script> [args]" >&2; exit 2; }

# GEOM, GAME_AT, PF_AT: the screen, and where the game and its playfield window
# (1010 wide) sit on it.
START=watch.sh        # the script that starts a game
ENVS=()               # what every script in the box is given (added to below)
PLATFORM=linux/amd64
GEOM=2960x1100x24
GAME_AT=1010,0
PF_AT=0,0
case $RIGNAME in
    ap)         MAKER=ap;  PORT=5903; AUDIO_PORT=45980; WINDOW=ap_emu/appf.py ;;
    bof)        MAKER=bof; PORT=5904; AUDIO_PORT=45981; WINDOW=bof_emu/bofpf.py
                # both of a game's displays are in one window: 1280x1110, or
                # Winchester's 3286x768 (its playfield goes under it)
                GEOM=3300x1720x24; GAME_AT=0,0; PF_AT=1300,0 ;;
    # 32-bit ARM games, run by qemu-arm: in the Mac's own CPU type, because an
    # Intel qemu-arm would itself be translated on Apple silicon.
    cgc|cgcpf)  MAKER=cgc; PORT=5905; AUDIO_PORT=45982; WINDOW=cgc_emu/cgcpf.py
                PLATFORM= ;;
    # Alice puts its own two windows at the left, 1846 wide together
    dp)         MAKER=dp;  PORT=5906; AUDIO_PORT=45983; WINDOW=dp_emu/dppf.py
                GAME_AT=0,0; PF_AT=1850,0 ;;
    # Predator's window moves itself to the left, up to 1320; Alien's two
    # screens are 2166 wide together
    pb|pbio)    MAKER=pb;  PORT=5907; AUDIO_PORT=45984; WINDOW=pb_emu/pbpf.py
                GAME_AT=0,0; GEOM=3200x1100x24; PF_AT=2190,0
                [ "$RIGNAME" = pb ] && { GEOM=2350x1100x24; PF_AT=1330,0; } ;;
    # an arm64 game run by qemu-aarch64; its playfield is Chicago Gaming's
    pedretti)   MAKER=pedretti; PORT=5908; AUDIO_PORT=45985; WINDOW=cgc_emu/cgcpf.py
                PLATFORM= ;;
    # Encore is an Intel program. Its 640x480 window is all there is to see: there
    # is no playfield window.
    p2k)        MAKER=p2k; PORT=5909; AUDIO_PORT=45986; WINDOW=
                GEOM=660x520x24; GAME_AT=0,0 ;;
    # 32-bit ARM. Nothing is on its screen: the app draws the display and the
    # switches from the rig's files (s1io.py). The emulator is in the image,
    # and the engine's ARM handler is left alone (emu_root.sh, S1_QEMU_SELF).
    spike1)     MAKER=spike1; PORT=5910; AUDIO_PORT=45987; WINDOW=
                PLATFORM=; START=start.sh; GEOM=640x480x24
                ENVS=(-e S1_BOX=1 -e S1_QEMU_SELF=1 -e S1_PIVOT=0
                      -e S1_WORK=/var/tmp/pad_spike1 -e S1_DEV=/run/devtmpfs
                      -e S1_QEMU=/opt/spike1/qemu-arm -e S1_SHIM_DIR=/opt/spike1) ;;
    *) echo "[box] no such emulator: $RIGNAME" >&2; exit 2 ;;
esac

SELF=$(cd "$(dirname "$0")" && pwd)
APP=$(cd "$SELF/../.." && pwd)
NAME=${PAD_RIGBOX_NAME:-pad-rig-$MAKER}
PORT=${PAD_RIGBOX_VNC_PORT:-$PORT}
AUDIO_PORT=${PAD_RIGBOX_AUDIO_PORT:-$AUDIO_PORT}
PLATFORM=${PAD_RIGBOX_PLATFORM-$PLATFORM}
GEOM=${PAD_VNC_GEOMETRY:-$GEOM}
VOL=$NAME-var
PAD_VNC_PASSWD=${PAD_VNC_PASSWD:-pinball}
TOOLS=/pad/app/tools
RIG=$TOOLS/${RIGNAME}_emu
UNSEEN=21          # our own exit codes: 1-20 are the rigs' watch.sh's
NOCUSE=22

PLAT=(); [ -n "$PLATFORM" ] && PLAT=(--platform "$PLATFORM")

# A GUI app started from Finder has launchd's PATH, with no docker on it;
# appended, so a user's own PATH wins (spkbox.sh, padbox.sh).
PATH=$PATH:/usr/local/bin:/opt/homebrew/bin:/opt/local/bin
PATH=$PATH:$HOME/.docker/bin:$HOME/.rd/bin:$HOME/.orbstack/bin
PATH=$PATH:/opt/podman/bin
PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
# Podman stands in for docker through a `docker` link to it, in one shim
# folder per user that every start reuses.
shim() {            # <engine>
    local d="${TMPDIR:-/tmp}/pad-docker-shim-$(id -u)"
    mkdir -p "$d" && ln -sf "$1" "$d/docker" && PATH="$d:$PATH"
}
if [ -n "${PAD_DOCKER:-}" ] && [ -x "$PAD_DOCKER" ]; then
    if [ "$(basename "$PAD_DOCKER")" = docker ]; then
        PATH=$(dirname "$PAD_DOCKER"):$PATH
    else
        shim "$PAD_DOCKER"
    fi
elif ! command -v docker >/dev/null 2>&1 && command -v podman >/dev/null 2>&1; then
    shim "$(command -v podman)"
fi
export PATH

command -v docker >/dev/null 2>&1 || {
    echo "[box] docker is not installed. In the app: Emulate tab (Stern) ->" >&2
    echo "[box] \"Set up emulator...\" installs what a Mac needs." >&2
    exit 1
}

box_up() { docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$NAME"; }

# The settings the rigs read, into the box. By NAME only, so docker takes the
# value from this script's environment: BOF_KEYS holds the update passphrases,
# and a value on the command line is there for every user's `ps`.
# PAD_AUDIO_CTL is a path on THIS machine; the box keeps a copy of its own
# (BOX_CTL, kept level by ctl_sync below).
BOX_CTL_DIR=/tmp/pad_ctl
BOX_CTL=$BOX_CTL_DIR/audio_ctl.json
for v in PAD_SLOT PAD_LABEL PAD_VISIBLE PAD_HIDDEN PAD_AUDIO PAD_AUDIO_ASKED \
         PAD_TITLE PAD_GAMEKEYS PADMODES_PORT PAD_PLAYLOG \
         BOF_KEYS BOF_PASS BOF_TITLE BOF_PADMODES_PORT \
         CGC_FRESH CGC_NO_MENU CGCPF_FRESH CGCPF_BOOT_S \
         PB_FRESH PBIO_FRESH PED_FRESH P2K_FRESH; do
    [ -n "${!v:-}" ] && { export "$v"; ENVS+=(-e "$v"); }
done
[ -n "${PAD_AUDIO_CTL:-}" ] && ENVS+=(-e "PAD_AUDIO_CTL=$BOX_CTL")

# as root, stdin passed through
box_exec() { exec docker exec -i -u 0 ${ENVS[@]+"${ENVS[@]}"} "$NAME" bash "$RIG/$SCRIPT" "$@"; }

# ---- the questions with no box to ask ---------------------------------------
# Asked every two seconds by the tab, so answered before anything is built.
case $SCRIPT in
    roomwatch.sh|playtail.sh|../ap_emu/playtail.sh)     # PAD-2616, PAD-2754: with no box there is no game to follow
        box_up || exit 0
        box_exec "$@" ;;
    status.sh)
        box_up && box_exec "$@"
        # status.sh's own idle answer (wsl=1 is "the rig answered")
        echo "wsl=1"; echo "running=0"
        # Spike 1's says these too: its emulator is in the image
        [ "$RIGNAME" != spike1 ] || printf '%s=%s\n' distro box game_procs 0 qemu_built 1 hwshim_built 1
        exit 0 ;;
    s1io.py)
        box_up || exit 1
        exec docker exec -i -u 0 ${ENVS[@]+"${ENVS[@]}"} "$NAME" python3 -u "$RIG/s1io.py" ;;
    stop.sh|cancel.sh)
        if box_up; then
            docker exec -u 0 ${ENVS[@]+"${ENVS[@]}"} "$NAME" bash "$RIG/$SCRIPT" "$@"
            docker rm -f "$NAME" >/dev/null 2>&1
            exit 0
        fi
        # a start still building the image or starting the box: end that too
        pkill -f "rigbox.sh $RIGNAME $START" 2>/dev/null
        echo "nothing running"; exit 0 ;;
    ctl.sh)
        box_up && box_exec "$@"
        echo '{"ok": false, "error": "the emulator is not running"}'; exit 1 ;;
    playfield)
        box_up || { echo "[box] the emulator is not running" >&2; exit 1; }
        [ -n "$WINDOW" ] || exit 0          # the screen has all there is
        # already open: the caller only wants to look at it
        docker exec "$NAME" pgrep -f "$WINDOW" >/dev/null 2>&1 && exit 0
        # As pad, detached: a window on the box's screen. It works the board
        # with ctl.sh inside the box, as these windows do off Windows.
        CTL=()
        case $RIGNAME in
            bof|dp) ;;             # their windows have no volume control
            *) [ -n "${PAD_AUDIO_CTL:-}" ] && CTL=(--audio-ctl "$BOX_CTL") ;;
        esac
        # its Stop emulator button: a file boxctl.py passes on (ctl_apply)
        [ "$RIGNAME" = ap ] && CTL+=(--stop-req "$BOX_CTL_DIR/stop_emulator_${PAD_SLOT:-0}.req")
        exec docker exec -d -u pad -e DISPLAY=:0 -e HOME=/home/pad \
            ${ENVS[@]+"${ENVS[@]}"} "$NAME" python3 "$TOOLS/$WINDOW" \
            "$@" ${CTL[@]+"${CTL[@]}"} ;;
    --shell)
        box_up || { echo "[box] the emulator is not running" >&2; exit 1; }
        exec docker exec -it -u 0 "$NAME" bash ;;
esac

docker info >/dev/null 2>&1 || {
    echo "[box] docker / podman is installed but not running - start it (the Stern" >&2
    echo "[box] Emulate tab's \"Start Docker\" button), then Start again." >&2
    exit 1
}

# ---- the rig has to be somewhere the engine can see --------------------------
# The box mounts the app's folder at /pad/app. Every Mac engine shares the home
# folder (colima: only that), and a bind mount of a folder it cannot see is an
# EMPTY folder, not an error (PAD-884). An installed app lives in /Applications,
# so what the rigs read is copied under home - refreshed every start.
under_home() { case "$1" in "$HOME"/*) return 0 ;; esac; return 1; }
stage() {
    local t=$APP/tools p=$APP/pinball_decryptor d r
    [ -f "$t/${RIGNAME}_emu/$START" ] || { echo "[box] no rig at $t/${RIGNAME}_emu" >&2; return 1; }
    d=$STAGE/pinball_decryptor
    mkdir -p "$STAGE/tools/spike2_emu/docker" "$d/plugins/ap" "$d/plugins/bof" \
             "$d/plugins/cgc" "$d/plugins/stern" "$d/plugins/pinball2000" \
             "$d/core/video_mode" || return 1
    # over the top, never rm -rf first: a live box has this folder mounted
    for r in ap_emu bof_emu cgc_emu cgcpf_emu dp_emu p2k_emu pb_emu pbio_emu \
             pedretti_emu proc_emu spike1_emu \
             spooky_emu jjp_emu padvm proc_modes replay rigbox; do
        cp -R "$t/$r" "$STAGE/tools"/ || return 1
    done
    cp "$t/rigboard.sh" "$t/blkwatch_core.py" "$t/modebot_core.py" "$t/battlebot_core.py" "$STAGE/tools"/ || return 1
    # the open project's changes laid over a game (PAD-2770); not boxlib.sh: a Mac's box keeps no saves
    mkdir -p "$STAGE/tools/xbox_emu" && cp "$t"/xbox_emu/project*.sh "$t/xbox_emu/lay_over.py" "$t/xbox_emu/boxrigs.sh" \
        "$STAGE/tools/xbox_emu"/ || return 1
    for r in pfweb.py rig_room.sh room_follow.py pfpage gpupick.py copylock.sh codeselect ensurebuild.sh playfield.py prebuilt.sh; do
        cp -R "$t/spike2_emu/$r" "$STAGE/tools/spike2_emu"/ || return 1
    done
    cp "$t/spike2_emu/docker/boxctl.py" "$t/spike2_emu/docker/binfmt.sh" \
       "$STAGE/tools/spike2_emu/docker"/ || return 1
    # the app's own code the rigs read: AP's title list, BoF's pck reader (an
    # import, so the packages around it too), CGC's mode compile command, the
    # Spike 1 card reader, the Pinball 2000 chips
    cp "$p"/*.py "$d"/ && cp "$p"/core/*.py "$d/core"/ \
        && cp "$p"/plugins/*.py "$d/plugins"/ \
        && cp "$p"/plugins/ap/games.py "$d/plugins/ap"/ \
        && cp "$p"/plugins/bof/*.py "$d/plugins/bof"/ \
        && cp "$p"/plugins/cgc/*.py "$d/plugins/cgc"/ \
        && cp "$p"/plugins/stern/*.py "$d/plugins/stern"/ \
        && cp "$p"/plugins/pinball2000/*.py "$d/plugins/pinball2000"/ \
        && cp -R "$p"/core/video_mode/engine "$d/core/video_mode"/
}
if { [ "$(uname -s)" = Darwin ] && ! under_home "$APP"; } || [ -n "${PAD_RIGBOX_STAGE:-}" ]; then
    STAGE=${PAD_RIGBOX_STAGE:-$HOME/Library/Application Support/pinball_decryptor/rig_box}
    under_home "$STAGE" || {
        echo "[box] $STAGE is not under your home folder; point PAD_RIGBOX_STAGE there" >&2
        exit 1; }
    stage || { echo "[box] could not copy the emulator into $STAGE" >&2; exit 1; }
    APP=$STAGE
    SELF=$STAGE/tools/rigbox
fi

# ---- the image: tagged by its sources, so a shipped fix arrives -------------
# The Mac's own CPU type of it gets a tag of its own (-own): an engine may hold
# one platform per tag, and the two must not push each other out.
# BOX_SRC is all the image is built from (scripts/toolbox_image.py: the same).
S1=$SELF/../spike1_emu
BOX_SRC=("$SELF/Dockerfile" "$SELF/entrypoint.sh" "$S1/prereqs.sh" "$S1/build_qemu.sh"
         "$S1/patch_qemu.py" "$S1/patch_qemu_exec.py" "$S1/s1hwshim.c")
DKSUM=$(cat "${BOX_SRC[@]}" 2>/dev/null | cksum | cut -d' ' -f1)
SRC=pad-rigs-emu:c$DKSUM
IMAGE=$SRC; [ -n "$PLATFORM" ] || IMAGE=$SRC-own
IMAGE=${PAD_RIGBOX_IMAGE:-$IMAGE}
# The same image ready-made (.github/workflows/toolbox.yml publishes it under
# the same tag). Any failure builds it here instead.
REMOTE=
[ -n "${PAD_RIGBOX_IMAGE:-}" ] || REMOTE=${PAD_TOOLBOX_REGISTRY:-ghcr.io/davidvanderburgh}/$SRC
fetch() {
    [ -n "$REMOTE" ] || return 1
    echo "[box] downloading the emulator container (once per app update that changes it)"
    if docker pull ${PLAT[@]+"${PLAT[@]}"} "$REMOTE" 2>&1 && docker tag "$REMOTE" "$IMAGE"; then
        docker rmi "$REMOTE" >/dev/null 2>&1     # one name is enough
        return 0
    fi
    echo "[box] the ready-made container could not be downloaded, so it is built on this Mac instead."
    return 1
}
build() {
    local ctx rc
    echo "[box] building $IMAGE (the first time takes several minutes)"
    ctx=$(mktemp -d "${TMPDIR:-/tmp}/pad-rigbox.XXXXXX") && cp "${BOX_SRC[@]}" "$ctx"/ || return 1
    BUILDKIT_PROGRESS=plain docker build ${PLAT[@]+"${PLAT[@]}"} -t "$IMAGE" "$ctx" 2>&1
    rc=$?
    rm -rf "$ctx"
    if [ "$rc" != 0 ]; then
        echo "[box] the emulator container did not build (docker exit $rc); the lines above say why." >&2
        [ -z "$PLATFORM" ] || {
            echo "[box] These games are Intel (x86-64) Linux programs: on Apple silicon the" >&2
            echo "[box] container engine must run those (Docker Desktop: Rosetta; colima does by default)." >&2; }
    fi
    return "$rc"
}

case $SCRIPT in
    --build) build; exit $? ;;
    # The Cache window, and whether the last start's game is still there, with no game up: a throwaway box on the same
    # volume.
    cache.sh|../xbox_emu/project_kept.sh)
        box_up && box_exec "$@"
        docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "disk=0 0"; exit 0; }
        exec docker run --rm -i ${PLAT[@]+"${PLAT[@]}"} ${ENVS[@]+"${ENVS[@]}"} -u 0 -v "$APP:/pad/app:ro" \
            -v "$VOL:/var/tmp" --entrypoint /bin/bash "$IMAGE" "$RIG/$SCRIPT" "$@" ;;
    "$START") ;;
    *) echo "[box] unknown command: $SCRIPT" >&2; exit 2 ;;
esac

# ---- the game files: each argument that is one, by its folder ----------------
# Dutch Pinball takes a disk image and an update, maybe from two folders.
MOUNTS=(); DIRS=(); BOXARGS=(); SEEN=(); HOSTS=()
for a in "$@"; do
    if [ -f "$a" ]; then
        d=$(cd "$(dirname "$a")" && pwd); n=0
        while [ "$n" -lt "${#DIRS[@]}" ] && [ "${DIRS[$n]}" != "$d" ]; do n=$((n + 1)); done
        [ "$n" -lt "${#DIRS[@]}" ] || { DIRS+=("$d"); MOUNTS+=(-v "$d:/pad/files/$n:ro"); }
        f=/pad/files/$n/$(basename "$a")
        BOXARGS+=("$f"); SEEN+=("$f"); HOSTS+=("$d")
    else
        BOXARGS+=("$a")
    fi
done
[ "${#SEEN[@]}" -gt 0 ] || { echo "$START: no such game file: ${1:-}" >&2; exit 2; }

docker image inspect "$IMAGE" >/dev/null 2>&1 || fetch || build || exit 1
# Images of older app versions go; both CPU types of this one stay.
docker images pad-rigs-emu --format '{{.Repository}}:{{.Tag}}' 2>/dev/null \
    | grep -v ":c$DKSUM" | while read -r old; do docker rmi "$old" >/dev/null 2>&1 || true; done

# One run at a time: a box left from an earlier run goes first.
docker rm -f "$NAME" >/dev/null 2>&1
docker volume create "$VOL" >/dev/null

fail() { docker rm -f "$NAME" >/dev/null 2>&1; exit "$1"; }

# --privileged: the rigs make mount, UTS and network namespaces, chroot and
# loop-mount cards - root's work on Windows too (`wsl -u root`). The box is a
# process of the engine's Linux VM with loopback-only ports, so this opens
# nothing on the Mac.
echo "[box] starting the emulator container"
docker run -d --rm --name "$NAME" ${PLAT[@]+"${PLAT[@]}"} --privileged \
    -p "127.0.0.1:$PORT:5900" -p "127.0.0.1:$AUDIO_PORT:$AUDIO_PORT" \
    -e "PAD_AUDIO_PORT=$AUDIO_PORT" -e "PAD_VNC_PASSWD=$PAD_VNC_PASSWD" \
    -e "PAD_VNC_GEOMETRY=$GEOM" -e "PAD_GAME_AT=$GAME_AT" -e "PAD_PF_AT=$PF_AT" \
    -v "$APP:/pad/app:ro" "${MOUNTS[@]}" -v "$VOL:/var/tmp" "$IMAGE" >/dev/null || {
    echo "[box] the emulator container did not start (docker said so above)" >&2; exit 1; }
RATE=""
for _ in $(seq 1 120); do
    RATE=$(docker exec "$NAME" cat /run/pad-box.ready 2>/dev/null) && [ -n "$RATE" ] && break
    box_up || break
    RATE=""; sleep 0.5
done
[ -n "$RATE" ] || {
    echo "[box] the emulator container did not come up:" >&2
    docker logs "$NAME" 2>&1 | tail -n 20 | sed 's/^/[box]   /' >&2
    fail 1; }
# The engine shares only some folders, and one it does not is EMPTY in the box.
n=0
for f in "${SEEN[@]}"; do
    docker exec "$NAME" test -f "$f" || {
        echo "[box] the container engine cannot see ${HOSTS[$n]}, so the emulator cannot" >&2
        echo "[box] read the game file. Move it under your home folder (Downloads is" >&2
        echo "[box] fine) and Start again." >&2
        fail "$UNSEEN"; }
    n=$((n + 1))
done

# SPIKE 1'S BOARDS are devices a program makes, which the engine's kernel has to
# offer: built in (Docker Desktop) or a module to load (colima, Podman).
if [ "$RIGNAME" = spike1 ]; then
    cuse() { docker exec -u 0 "$NAME" bash "$TOOLS/rigbox/cuse.sh"; }
    cuse || {
        docker run --rm --privileged --pid=host ${PLAT[@]+"${PLAT[@]}"} --entrypoint nsenter \
            "$IMAGE" -t 1 -m modprobe cuse
        cuse
    } || {
        echo "[box] the container engine's Linux has no CUSE, which Spike 1's boards need." >&2
        echo "[box] Docker Desktop's and colima's have it." >&2
        fail "$NOCUSE"; }
fi

# TRY IT'S FOLDERS (the Modes tab, a video mode) are COPIED in: they can sit in
# macOS's temp folder, which colima does not share, and the rigs read them once,
# at the start.
for v in PADMODES_DIR PADVM_DIR BOF_PAD_OVERLAY PAD_MODS S1_PAD_OVERLAY PAD_PROJECT; do
    d=${!v:-}
    [ -n "$d" ] || continue
    case "$d" in kept:*) ENVS+=(-e "$v=$d"); continue ;; esac   # the game made last time, still in the box (project.sh)
    COPYFILE_DISABLE=1 tar -C "$d" -cf - . | docker exec -i -u 0 "$NAME" sh -c \
        "mkdir -p /pad/in/$v && tar --no-same-owner -xf - -C /pad/in/$v && chmod -R a+rX /pad/in/$v" || {
        echo "[box] the modes in $d could not be copied into the container" >&2; fail 1; }
    ENVS+=(-e "$v=/pad/in/$v")
done

echo "[box] the picture is at vnc://:$PAD_VNC_PASSWD@localhost:$PORT (Screen Sharing)"

# THE SPEAKER, on the Mac: the box's sound server serves its output raw on
# $AUDIO_PORT (entrypoint.sh); ffplay, from the ffmpeg the app already needs on
# macOS, plays it, and exits when the box is removed. Detached with its output
# to a file, because this script returns while the game runs and the app reads
# this script's output until every holder of it is gone.
if [ "${PAD_AUDIO:-0}" = 1 ] && [ "$(uname -s)" = Darwin ]; then
    if command -v ffplay >/dev/null 2>&1; then
        CH=(-ac 2)
        ffplay -hide_banner -h demuxer=s16le 2>/dev/null | grep -q -- '-ch_layout' \
            && CH=(-ch_layout stereo)
        nohup ffplay -hide_banner -loglevel error -nodisp -autoexit \
            -fflags nobuffer -flags low_delay -f s16le -ar "$RATE" "${CH[@]}" \
            "tcp://127.0.0.1:$AUDIO_PORT" < /dev/null > "${TMPDIR:-/tmp}/$NAME-audio.log" 2>&1 &
    else
        echo "[box] no ffplay on this Mac, so this run is silent (brew install ffmpeg)" >&2
    fi
fi

# THE VOLUME FILE, both ways, as Spooky's box does it (spkbox.sh, PAD-1177):
#   ctl_feed   the Mac's file, sent whenever it changes (base64, one line)
#   ctl_apply  the window's change, into the Mac's file; its Stop emulator,
#              as the file the tab watches for (PAD_STOP_REQ)
#   ctl_sync   both, until THIS box is gone, detached from the app's output
ctl_feed() {
    local last="" cur beat=0
    while :; do
        cur=$(cat "$PAD_AUDIO_CTL" 2>/dev/null) || cur=""
        if [ -n "$cur" ] && [ "$cur" != "$last" ]; then
            printf 'PUT ctl %s\n' "$(printf '%s\n' "$cur" | base64 | tr -d '\n')" || return 0
            last=$cur
        fi
        # a word now and then, so a box that has gone ends this too
        beat=$(( beat + 1 ))
        if [ "$beat" -ge 8 ]; then beat=0; echo NOP || return 0; fi
        sleep 0.25
    done
}
ctl_apply() {
    local line
    while IFS= read -r line; do
        case $line in
            "CTL "*) printf '%s\n' "${line#CTL }" > "$PAD_AUDIO_CTL.box.tmp" &&
                         mv -f "$PAD_AUDIO_CTL.box.tmp" "$PAD_AUDIO_CTL" ;;
            STOP) [ -n "${PAD_STOP_REQ:-}" ] && : > "$PAD_STOP_REQ" ;;
        esac
    done
}
box_id() { docker inspect -f '{{.Id}}' "$NAME" 2>/dev/null; }
ctl_sync() {
    local id
    id=$(box_id) || return 0
    [ -n "$id" ] || return 0
    # the next run's box has the same name: this one's sync ends with its box
    while [ "$(box_id)" = "$id" ]; do
        ctl_feed |
            docker exec -i -u 0 -e "PAD_SLOT=${PAD_SLOT:-0}" "$NAME" \
                python3 "$TOOLS/spike2_emu/docker/boxctl.py" "$BOX_CTL_DIR" |
            ctl_apply
        sleep 1
    done
}
if [ -n "${PAD_AUDIO_CTL:-}" ]; then
    ctl_sync < /dev/null >> "${TMPDIR:-/tmp}/$NAME-ctl.log" 2>&1 &
fi

docker exec -u 0 ${ENVS[@]+"${ENVS[@]}"} "$NAME" bash "$RIG/$START" "${BOXARGS[@]}"
rc=$?
# A start that did not bring the game up leaves nothing worth keeping.
[ "$rc" = 0 ] || docker rm -f "$NAME" >/dev/null 2>&1
exit "$rc"
