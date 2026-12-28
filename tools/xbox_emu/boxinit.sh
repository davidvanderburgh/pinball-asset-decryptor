#!/bin/bash
# boxinit.sh <box folder> <rig script> <arguments...> - the first process of a
# box (box.sh): it runs the rig's ordinary run_game.sh and stays for as long as
# the game does.  Its exit ends everything in the box.
BOX=$1 RUN=$2; shift 2
export PAD_BOX=$BOX PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 PAD_GAMEKEYS=0 PAD_SAVES=0
export PAD_BOARD=$BOX/board
PAD_BOX_BOOT=1 bash "$RUN" "$@"
echo $? > "$BOX/rc.new"; mv "$BOX/rc.new" "$BOX/rc"
[ "$(cat "$BOX/rc")" = 0 ] || exit 1
gone=0
while [ $gone -lt 3 ]; do
    sleep 1 &
    wait
    up=0
    while IFS= read -r d; do
        p=$(cat "$d/game.pid" 2>/dev/null)
        [ -n "$p" ] && kill -0 "$p" 2>/dev/null && up=1
    done < <(tail -n +2 "$BOX/boxed")
    [ $up = 1 ] && gone=0 || gone=$((gone + 1))
done
