#!/bin/bash
# cgcthaw.sh <state folder> <build> <kept settings> - criu puts a frozen game back
# (PAD-2502).  run_game.sh calls it with the rig folder ready and nothing running.
# Writes $CGC_RIG/game.pid.  Exit 1: it would not go; criu's log is kept as
# $CGC_ROOT/restore<slot>.failed.log.
set -u
. "$(dirname "$0")/cgcpath.sh"
D=$1
R=$CGC_RIG/root
EXT=()
while read -r in out; do EXT+=(--external "mnt[${in//\//_}]:$out"); done < <(cgc_root_mounts "$2" "$3")
{ echo "mount --make-rprivate /"; cgc_root_script "$R"; echo 'cd /; exec "$@"'; } > "$CGC_RIG/thaw.sh"
rm -f "$D/restored.pid"
for _ in 1 2 3 4 5 6 7 8; do
    if unshare -m bash "$CGC_RIG/thaw.sh" "$CGC_CRIU" restore -D "$D" -v4 -o restore.log -d \
        --pidfile "$D/restored.pid" --root "$R" "${EXT[@]}" < /dev/null > "$CGC_RIG/ns.out" 2>&1; then
        cat "$D/restored.pid" > "$CGC_RIG/game.pid"
        exit 0
    fi
    # a log that grew after the state was made: back to the length it had
    bad=$(grep -a 'has bad size' "$D/restore.log" | tail -1)
    f=$(sed -n 's/.*File \(.*\) has bad size.*/\1/p' <<<"$bad")
    want=$(sed -n 's/.*expect \([0-9]*\).*/\1/p' <<<"$bad")
    case "/$f" in /tmp/*) f=$CGC_RIG/$f ;; /pad/rig/*) f=$CGC_RIG/${f#pad/rig/} ;; *) break ;; esac
    [ -n "$want" ] && [ -f "$f" ] && truncate -s "$want" "$f" || break
    rm -f "$D/restored.pid"
done
cp "$D/restore.log" "$CGC_ROOT/restore$CGC_SLOT.failed.log" 2>/dev/null
echo "The state would not load:" >&2
grep -a Error "$D/restore.log" 2>/dev/null | tail -5 >&2
exit 1
