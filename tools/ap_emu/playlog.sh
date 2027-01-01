# playlog.sh - sourced by every rig's launcher (PAD-2754): PAD_PLAYLOG=1 asks for the Sound and video log.
#   playlog_begin <rig folder>   makes <rig>/played.jsonl, which the game's hook appends to, and sets PLAYLOG_ENV, the
#                                words its environment needs. Without PAD_PLAYLOG=1 both stay away and the game is stock.
# Call it after the launcher emptied the rig folder. What a line holds: pinball_decryptor/core/play_log.py.
playlog_begin() {
    PLAYLOG_ENV=""
    rm -f "$1/played.jsonl"
    [ "${PAD_PLAYLOG:-0}" = 1 ] || return 0
    : > "$1/played.jsonl" && chmod 666 "$1/played.jsonl" || return 0
    PLAYLOG_ENV="PAD_PLAYLOG_FILE=$1/played.jsonl"
}
# playlog_off <rig folder> <why>   the log cannot listen to this game: the app shows the sentence above the list
playlog_off() {
    [ -f "$1/played.jsonl" ] && printf '{"s": %s, "log": "off", "why": "%s"}\n' "$(date +%s.%N)" "$2" >> "$1/played.jsonl"
    return 0
}
# playlog_so <rig folder>   the listener for programs that play through SDL2_mixer or GStreamer (padplaylog.c), copied
#                           into the rig: PLAYLOG_SO is its path. Fails when it can be neither found nor built.
playlog_so() {
    local d; d=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
    PLAYLOG_SO=$1/padplaylog.so
    [ -f "$d/../spike2_emu/prebuilt.sh" ] && . "$d/../spike2_emu/prebuilt.sh" || pad_prebuilt_ok() { return 1; }
    if pad_prebuilt_ok "$d/prebuilt" playlog; then
        pad_prebuilt_put "$d/prebuilt" padplaylog.so "$PLAYLOG_SO"
    else
        gcc -shared -fPIC -O2 -s -o "$PLAYLOG_SO" "$d/padplaylog.c" -ldl
    fi && chmod 755 "$PLAYLOG_SO" && [ -s "$PLAYLOG_SO" ] || { PLAYLOG_SO=""; return 1; }
}
