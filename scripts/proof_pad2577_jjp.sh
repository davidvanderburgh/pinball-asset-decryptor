#!/bin/bash
# PAD-2577 on a Jersey Jack title, hidden and muted: proof_pad2577_jjp.sh <out dir> <iso> <mode folder: the stage's try>
# As root in Ubuntu on the first JJP rig, with the title's key. The rig and its helpers are proof_pad2497_jjp.sh's.
# Four power ups: inside theme 2's dates (worn, the Theme row's file says so, theme 1 kept as the pick), after them
# (theme 1 again), inside them again with theme 1 picked on the row, and a last one where that pick must hold.
KIT=$(dirname "$0")/proof_pad2497_jjp.sh; N=$(grep -n '^boot; grep -a "themes:' "$KIT" | head -1 | cut -d: -f1)
eval "$(head -n $((N - 1)) "$KIT" | sed 's/WHO=PAD-2497;/WHO=PAD-2577;/')"
CFG=$(find "$MODES" -name themes.cfg | head -1); cp "$CFG" "$OUT/themes.cfg.kept"
KEPT=$(find "$JAIL"/perm "$JAIL"/jjpe/perm -name theme.dates 2>/dev/null); [ -n "$KEPT" ] && rm -f $KEPT      # an earlier run's of this script
dates() { sed -i "s/^dates\t2\t.*/dates\t2\t$(date -d "$1 days" +%m%d)\t$(date -d "$2 days" +%m%d)/" "$CFG"; say "dates of theme 2: $(grep -a ^dates "$CFG" | cut -f3,4 | tr '\t' ' ')"; }
adj() { local f; f=$(ls "$JAIL"/jjpe/gen1/*/vf/adj/"$1" 2>/dev/null | head -1); [ -n "$f" ] && od -An -tu1 -N1 "$f" | tr -d ' ' || echo none; }
note() { find "$JAIL"/perm "$JAIL"/jjpe/perm -name theme.dates 2>/dev/null | head -1 | xargs -r cat; }
up() { boot; grep -a "themes by date\|themes: .* on$\|themes: .* shows" "$LOG" | cut -c1-170 | head -5 | sed 's/^/    log: /'; say "  the rows' files: theme $(adj pad_theme), music $(adj pad_musicmode); kept: $(note)"; }
worn() { grep -aq "themes by date: today is [0-9]*: Winter is worn (the operator.s pick, Standard, is kept)" "$LOG" && echo 1; }
dates -1 +1; up; check "inside its dates theme 2 is worn" "$(worn)"
check "the Theme row says theme 2" "$([ "$(adj pad_theme)" = 1 ] && echo 1)"; check "its music mode came along" "$([ "$(adj pad_musicmode)" = 1 ] && echo 1)"; shots 1_dated 4
dates -10 -5; up; check "after its dates nothing is worn" "$([ -z "$(worn)" ] && echo 1)"
check "the Theme row is back on theme 1" "$([ "$(adj pad_theme)" != 1 ] && echo 1)"; check "and so is the music" "$([ "$(adj pad_musicmode)" != 1 ] && echo 1)"; shots 2_after 4
dates -1 +1; up; check "inside its dates theme 2 is worn again" "$(worn)"
say "theme 1 picked on the row"; row 0; sleep 3; say "  kept: $(note)"; shots 3_picked 2
up; check "the pick holds until the dates end" "$([ -z "$(worn)" ] && [ "$(adj pad_theme)" = 0 ] && echo 1)"; shots 4_holds 4
for f in $(find "$JAIL"/perm "$JAIL"/jjpe/perm -name theme.dates 2>/dev/null); do rm -f "$f"; done
cp "$OUT/themes.cfg.kept" "$CFG"
say "PROOF $VERDICT"
