# clipsound.sh - what a muted Spooky game plays, kept for a video of a replay and never heard (PAD-2469).
# Sourced by run_game.sh and proc/run_game.sh.
#
#   clip_sound <alsa|sdl> <rig folder> <the game's user> <folder to keep it in> ["rate channels [f32]"]
#
# The game's sound goes into a pipe. jjpaudiocap.py empties it as fast as the game runs (<rig folder>/padspeed, 1x without
# one), which keeps its mixer in time, and writes <folder>/sound.<n>.wav and sound.fmt. CLIP_ENV is what the game's environment needs for that.
#   alsa   Godot and Unity: ALSA's default device is a file over the null device
#   sdl    the P-ROC games: SDL's disk driver, bare samples; spprun.py says their rate in <rig>/mixer
clip_sound() {
    local how=$1 rig=$2 user=$3 keep=$4 fifo=$2/pad_audio.fifo raw=()
    pkill -f "jjpaudiocap.py --fifo $rig/" 2>/dev/null
    rm -f "$fifo" "$rig/mixer"
    [ -z "${5:-}" ] || echo "$5" > "$rig/mixer"
    mkfifo "$fifo" && chown "$user": "$fifo" || return 1
    [ "$how" = sdl ] && raw=(--raw "$rig/mixer")
    setsid -f python3 "$(dirname "${BASH_SOURCE[0]}")/../jjp_emu/jjpaudiocap.py" --fifo "$fifo" --live \
        --clock "$rig/padspeed" --out "$keep/sound.log" --wav "$keep/sound" ${raw[@]+"${raw[@]}"} < /dev/null > "$keep/sound.err" 2>&1
    CLIP_ENV="PAD_TRACE_SCORES=1"
    if [ "$how" = sdl ]; then
        CLIP_ENV="$CLIP_ENV SDL_DISKAUDIOFILE=$fifo"
        return 0
    fi
    cat > "$rig/asound.conf" <<ASOUND
pcm.!default {
    type file
    slave.pcm "null"
    file "$fifo"
    format "wav"
}
pcm.null { type null }
ctl.!default { type null }
ASOUND
    chmod 644 "$rig/asound.conf"
    CLIP_ENV="$CLIP_ENV ALSA_CONFIG_PATH=$rig/asound.conf"
}
