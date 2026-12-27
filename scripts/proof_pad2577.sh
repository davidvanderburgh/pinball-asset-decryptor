#!/bin/bash
# PAD-2577 rig proof: proof_pad2577.sh <staged game dir> <update> (run as root in PAD-Runtime; hidden, muted, own slot)
# The project is proof_pad2577_stage.py's: theme 2 has dates, yesterday to tomorrow. Four starts of the game:
#   1 inside the dates: theme 2 is worn; the page changes another row and saves, which must keep theme 1 as the pick
#   2 the dates are over: theme 1 again            3 inside the dates again: theme 2, and the page picks theme 1
#   4 still inside the dates: the pick holds
# The rig's names and drives are proof_pad2497.sh's, up to its first start. OTHER="l r": the taps that change another row.
D=$1; UPD=$2
KIT=$(dirname "$0")/proof_pad2497.sh; N=$(grep -n '^    bof_\*) rm -rf' "$KIT" | head -1 | cut -d: -f1)
eval "$(head -n $((N - 2)) "$KIT" | sed 's/^WHO=.*/WHO=PAD-2577-$NAME/; s/pad2497_/pad2577_/g')"
VERDICT=PASS
check() { if eval "$2"; then say "  ok: $1"; else say "  FAIL: $1"; VERDICT=FAIL; fi; }
CFG=$(find "$D/$PAD_REL" -name themes.cfg | head -1); FRESH=$D/saved.cfg; SRC=$D/$PAD_REL; rm -f "$FRESH"
dates() { sed -i "s/^dates\t2\t.*/dates\t2\t$(date -d "$1 days" +%m%d)\t$(date -d "$2 days" +%m%d)/" "$CFG"; say "dates of theme 2: $(grep -a ^dates "$CFG" | cut -f3,4 | tr '\t' ' ')"; }
case $NAME in spooky_beetlejuice) SUB=bj ;; spooky_looney) SUB=looney ;; *) SUB= ;; esac      # a Spooky rig keeps every title's
where() { find "$(store)/$SUB" -name pad_settings.cfg 2>/dev/null | head -1; }
keep() {        # keep: the settings as saved, for the next start (a rig makes the game's folder again, a machine keeps it)
    local f; f=$(where); check "the settings are saved" '[ -n "$(where)" ]'; [ -n "$f" ] || return
    SET=$f; cp "$f" "$FRESH"; sed 's/^/    /' "$FRESH" | grep -a "theme\|music" | tee -a "$PROOF"; }
plant() {
    [ -f "$FRESH" ] || return
    case $NAME in
        ap_*) rm -rf "$AP_RIG/game"
            ( for _ in $(seq 1 900); do ls -d "$AP_RIG"/game/pad "$AP_RIG"/game/*/pad 2>/dev/null | grep -q . && {
                cp "$FRESH" "$SET"; chmod 666 "$SET"; break; }; sleep 0.1; done ) & ;;
        dp_*) rm -rf "$DP_RIG/vm"
            ( for _ in $(seq 1 1800); do [ -d "$DP_RIG/vm/modes" ] && { cp "$FRESH" "$SET"; chmod 666 "$SET"; break; }; sleep 0.05; done ) & ;;
        pb_*) rm -rf "$D/vm2"; cp -r "$SRC" "$D/vm2"; cp "$FRESH" "$D/vm2/pad_settings.cfg"; export PADVM_DIR=$D/vm2 ;;
        spooky_rm) mkdir -p "$D/set/RickAndMorty/config"; cp "$FRESH" "$D/set/RickAndMorty/config/pad_settings.cfg"
            chmod -R a+rwX "$D/set"; export SPK_GAME_SETTINGS=$D/set ;;
    esac
}
start() { [ -n "$BOOT" ] && { down "$BOOT"; sleep 3; plant; }; BOOT=$1; rm -f "$(log_file)" 2>/dev/null; boot; grep -a "themes by date" "$(log_file)" | tail -2 | sed 's/^/    log: /' | tee -a "$PROOF"; }
row() {         # row <picture> <taps...>: the settings page, these taps, a picture, saved
    local k N0 p=$1; shift
    for k in 1 2 3 4 5; do
        N0=$(wc -l < "$(log_file)" 2>/dev/null || echo 0)
        flip l on; flip r on; sleep 6; flip l off; flip r off; sleep 1.2
        tail -n +"$((N0 + 1))" "$(log_file)" | grep -a -i -q "settings page" && break
        say "page not open yet (try $k)"; sleep 8
        [ $k = 5 ] && { say "FAIL: no settings page"; exit 3; }
    done
    shot "${p}_open"; for k in "$@"; do tap "$k"; done; shot "${p}_done"
    flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 3
}
kept() { local v; v=$(grep -aE '^(set\.)?theme *=' "$FRESH" | head -1); case $v in ""|"set.theme = 0"|"theme = 1") return 0 ;; esac; return 1; }
worn() { grep -aq "themes by date: today is [0-9]*: theme 2 is worn (the operator's pick, theme 1, is kept)" "$(log_file)" && ! usual; }
usual() { grep -aq 'theme 1 ([A-Za-z]*) on\|theme 1 "[A-Za-z]*" of [0-9]* on' "$(log_file)"; }
case $NAME in
    bof_*) rm -rf "$BOF_HOME_DIR" ;;
    *) f=$(where); [ -n "$f" ] && { cp -p "$f" "$D/kept_settings.cfg"; KEPT=$f; rm -f "$f"; } ;;
esac
case $NAME in pb_*) TH="l l l r"; O=${OTHER-r} ;; spooky_*) TH="r"; O= ;;     # the Theme row alone
    *) TH="r"; O=${OTHER-l r} ;; esac
BOOT=
say "=== $NAME, slot $S, $UPD (hidden, muted), $(date +%F)"
dates -1 +1; start 1; check "inside its dates theme 2 is worn" worn; some 1_dated
row 1_page $O; keep; check "the page kept theme 1 as the pick" kept
dates -10 -5; start 2; check "after its dates theme 1 is on" usual; some 2_after
dates -1 +1; start 3; check "inside its dates theme 2 is worn again" worn; some 3_dated
row 3_page $TH $TH; keep; check "the pick, theme 1, is noted for these dates" "grep -aq '^theme_skip *= *2:' '$FRESH'"
start 4; check "the pick, theme 1, holds until the dates end" usual; some 4_picked
say "VERDICT $NAME $VERDICT"
