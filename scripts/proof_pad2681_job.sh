#!/bin/bash
# proof_pad2681_job.sh <key> <card> - a rigbatch job (hidden and muted): the drop target blocks on a real game.
#
#   DT_DIR=<proof_pad2681_stage.py's folder> rigbatch.sh --who PAD-2681 <list> -- bash scripts/proof_pad2681_job.sh
#
# In one game, for each bank: with no target down a reset fires nothing; with one target's switch held down the reset
# fires the bank's coil (the shim's [coildrive] lines, PAD_COIL_PROBE=1). A knock-down fires its coil with the targets
# up. Then: a second reset within a second is refused, and one on a tilted ball. results.txt has a line for each.
: "${DT_DIR:?DT_DIR is the folder proof_pad2681_stage.py made}"
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
JOB_OUT=$DT_DIR/$1/out; rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
job_begin "$1" "$2"
D=$DT_DIR/$1; S=/var/tmp/PAD-2681.$1; ML=$DUMP/mode.log; GZ=${LOG:-$PAD_LOGDIR/gzwatch.log}; R=$JOB_OUT/results.txt
trap 'cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; cp "$LIST" "$JOB_OUT/switches.txt" 2>/dev/null; grep -a "\[coildrive\]" "$GZ" > "$JOB_OUT/coils.txt" 2>/dev/null; rm -rf "$S"; job_cleanup' EXIT
rm -rf "$S"; mkdir -p "$S"; : > "$R"; bad=0
bash "$W/tools/spike2_emu/modes/sdk/build_mode.sh" -o "$S/pad_mode.so" $(ls "$D"/mode*.c | sort -V) > "$JOB_OUT/build.txt" 2>&1 < /dev/null \
    || job_fail "compile: $(tail -1 "$JOB_OUT/build.txt")"
cp "$D/game.port" "$S/game.port"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so PAD_COIL_PROBE=1
job_boot 40
job_wait_attract 600 || job_fail "$JOB_WHY"
hold() { python3 "$RIG/swhold.py" "$1" "$2" > /dev/null 2>&1 < /dev/null; }
note() { echo "$1 $2: $3" >> "$R"; job_say "$1 $2: $3"; [ "$1" = ok ] || bad=$((bad + 1)); }
# move <mode number>: started; SAID = the runtime's line, COIL = the coils the game fired within 200 ms of the request
move() {
    local g l
    g=$(grep -ac "" "$GZ"); l=$(grep -ac "" "$ML")
    bash "$RIG/modes/tryit.sh" start-code "drop$1" > /dev/null 2>&1 < /dev/null
    job_sleep "${2:-2}"
    SAID=$(tail -n +$((l + 1)) "$ML" | grep -a "drop targets: .* asked" | sed 's/.*drop targets: //' | tr '\n' ';' | cut -c1-200)
    COIL=$(python3 - "$ML" "$GZ" "$l" "$g" <<'PY'
import re, sys
def rest(p, n):
    return open(p, "rb").read().decode("latin-1").split("\n")[int(n):]
asked = [int(m[1]) for m in (re.match(r"\s*(\d+) .*drop targets: \S+ asked the game", x) for x in rest(sys.argv[1], sys.argv[3])) if m]
fired = [(int(m[1]), m[2], m[3]) for m in (re.search(r"\[coildrive\] (\d+) ms (node \d+ coil \d+: )(\S+ \S+ for \d+ ms)", x) for x in rest(sys.argv[2], sys.argv[4])) if m]
out = {}
for t, c, p in fired:                  # the game's answer comes within 200 ms of the request: its light show's flashers are not it
    for a in asked:
        if 0 <= t - a <= 200:
            out.setdefault(c, "%s%s at +%d ms;" % (c, p, t - a))
print("".join(out.values()), end="")
PY
)
}
job_start_game || job_fail "$JOB_WHY"
job_sleep 6
grep -a "drop targets:" "$ML" | tail -8 > "$JOB_OUT/found.txt"
mapfile -t CAND < <(awk '/^[0-9]/ { n = $0; sub(/^([0-9-]+[ \t]+)+/, "", n); if (tolower(n) ~ /drop|^bank|bashpool|bash pool|instrument|trex|t-rex|crumb|inline|dance/) print $1 "|" n }' "$LIST")
# a game whose switch list names none of them (Led Zeppelin Pro shows "?"): the unnamed ones
[ ${#CAND[@]} -gt 0 ] || mapfile -t CAND < <(awk '/^[0-9]/ && $NF == "?" { print $1 "|node " $3 " switch " $4 }' "$LIST")
job_say "switches: ${CAND[*]}"
declare -A UPC UPI; HELD= KNOCK=
n=0
while read -r i bank to; do
    case "$to" in twice) TWICE=$i; continue ;; tilt) TILT=$i; continue ;; esac
    [ "$bank" = "*" ] && { ALL=$i; continue; }
    # the game takes no request while its own process for the bank still runs: time for a raise before to end
    for t in 1 2 3; do
        [ "$to" = down ] && job_sleep 8
        move "$i"; IDLE=$COIL; [ "$to" = down ] && [ -z "$IDLE" ] || break
    done
    if [ "$to" = up ]; then
        found=
        mapfile -t ORDER < <({ printf '%s\n' "${CAND[@]}" | grep -iE "${bank/_/ }"; printf '%s\n' "${CAND[@]}" | grep -viE "${bank/_/ }"; })
        for c in "${ORDER[@]}"; do
            [ -n "$c" ] || continue
            hold "${c%%|*}" 1; job_sleep 1.2
            move "$i"; hold "${c%%|*}" 0; job_sleep 1.5
            if [ -n "$COIL" ] && [ "$(sed 's/ at .*//' <<< "$COIL")" != "$(sed 's/ at .*//' <<< "$IDLE")" ]; then found="$c"; break; fi
        done
        [ -n "$found" ] && { note ok "$bank up" "$found held down -> $COIL (none down: ${IDLE:-nothing}) | $SAID"; HELD=${found%%|*}; UPC[$bank]=$(grep -aEo 'node [0-9]+ coil [0-9]+:' <<< "$COIL" | head -1); } \
            || { grep -q " $bank down" "$D/moves.txt" && UPI[$bank]=$i; }   # some games keep their own up / down state: asked again after a knock-down
        [ -n "$found" ] || [ -n "${UPI[$bank]:-}" ] || note BAD "$bank up" "no coil for any of ${#ORDER[@]} switches | $SAID"
    else
        # and again with the targets falling as the coil fires: what the game does next is its own rules
        job_sleep 8; g=$(grep -ac "" "$GZ"); l=$(grep -ac "" "$ML")
        bash "$RIG/modes/tryit.sh" start-code "drop$i" > /dev/null 2>&1 < /dev/null
        # the knock-down is the coil that is not the bank's reset one: the game may raise the bank before it knocks it down
        K=$(tr ';' '\n' <<< "$IDLE" | grep -aEo 'node [0-9]+ coil [0-9]+:' | grep -vxF "${UPC[$bank]:-none}" | head -1)
        for n in $(seq 1 100); do tail -n +$((g + 1)) "$GZ" | grep -a '\[coildrive\]' | grep -aqF "${K:-coildrive}" && break; sleep 0.03; done
        DOWN=$(printf '%s\n' "${CAND[@]}" | grep -viE "reset" | grep -iE "$(sed 's/bashpool/lil/; s/_/ /' <<< "$bank")|^[0-9]+[|](drop|[^|]*drop target[^|]*)$" | cut -d'|' -f1 | head -4)
        for c in $DOWN; do hold "$c" 1; done
        job_sleep 4; FELL="${K:-no coil} then "$(tail -n +$((g + 1)) "$GZ" | grep -a '\[coildrive\]' | grep -aEo '[0-9]+ ms node [0-9]+ coil [0-9]+: (pulse|fired)[^,]*' | head -14 | tr '\n' ';')
        for c in $DOWN; do hold "$c" 0; done
        job_say "$bank down with switches" $DOWN "closing: $FELL"; echo "fell $bank: $FELL" >> "$R"
        [ -n "$IDLE" ] && note ok "$bank down" "$IDLE | $SAID" || note BAD "$bank down" "no coil | $SAID"
        if [ -n "${UPI[$bank]:-}" ]; then
            # the game reads the target's own switch a second after the knock: it stays closed until the reset
            job_sleep 8; for c in $DOWN; do hold "$c" 1; done; move "$i" 4; move "${UPI[$bank]:-}"; KNOCK=$i
            for c in $DOWN; do hold "$c" 0; done
            [ -n "$COIL" ] && note ok "$bank up" "after a knock-down -> $COIL | $SAID" || note BAD "$bank up" "no coil after a knock-down | $SAID"
        fi
    fi
done < "$D/moves.txt"
job_sleep 1.5
if [ -n "$HELD$KNOCK" ]; then
    if [ -n "$HELD" ]; then hold "$HELD" 1; job_sleep 1.2; else job_sleep 8; move "$KNOCK"; job_sleep 8; fi
    move "$ALL"; [ -n "$HELD" ] && hold "$HELD" 0
    [ -n "$COIL" ] && note ok "all up" "$COIL | $SAID" || note BAD "all up" "no coil | $SAID"
    job_sleep 2; move "$TWICE" 2
    grep -q "too soon" <<< "$SAID" && note ok "twice at once" "$SAID" || note BAD "twice at once" "$SAID"
fi
T=$(awk '{ n = tolower($0) } n ~ /tilt/ && n !~ /slam/ && /^[0-9]/ { print $1; exit }' "$LIST")
if [ -n "$T" ]; then
    move "$TILT" 1; l=$(grep -ac "" "$ML")
    for n in 1 2 3 4; do job_press "$T" 150; job_sleep 1.5; done
    SAID=$(tail -n +$((l + 1)) "$ML" | grep -a "drop targets: .* asked" | sed 's/.*drop targets: //' | tr '\n' ';' | cut -c1-200)
    grep -qE "refused .(tilted|no game in play)" <<< "$SAID" && note ok "on a tilt" "$SAID" || note BAD "on a tilt" "$SAID"
fi
job_dead && job_fail "the game died: $(job_died_why)"
[ "$bad" = 0 ] || job_fail "$bad not proven: $(grep '^BAD' "$R" | tr '\n' ';' | cut -c1-300)"
job_pass "$(grep -c '^ok' "$R") proven"
