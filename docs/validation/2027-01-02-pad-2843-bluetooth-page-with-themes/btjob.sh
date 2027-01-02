#!/bin/bash
# PAD-2843 job (PAD-2434's btjob.sh): btjob.sh <key> <card>
# The Bluetooth headphones plugin v0.6.3 and PAD's mode runtime in one game, in the card's order (mode.so left of
# menu.so), with what else the card carries: PADBT_WITH, any of themes, picture, speaker joined by "+" (picture: at normal, or PADBT_BRIGHT=1 for a changed one).
# PADBT_RUNTIME: the mode.so to run (default this tree's; the one before the fix for the control).
RIG=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../tools/spike2_emu" && pwd)
. "$RIG/rigjob.sh"
job_begin "${1:?key}" "${2:?card}"
G=$ROOT
STORE=${BT_STORE:-/mnt/c/tmp/PAD-2843/store/bluetooth}
rm -rf "$G/dump/spikebt" "$G/usr/local/spikebt" "$G/tmp/spikebt-game.log" "$G/dump/padbt"
mkdir -p "$G/usr/local/spikebt" "$G/dump/padbt"
tar xzf "$STORE/spike-pinball-bluetooth-armv7.tar.gz" -C "$G/usr/local/spikebt"
( cd "$G/usr/local/spikebt" && sha256sum -c SHA256SUMS ) > "$JOB_OUT/sums.txt" 2>&1 || job_fail "the release's own SHA256SUMS does not check out in the guest"
sha256sum "$STORE"/*.tar.gz > "$JOB_OUT/archives.txt"
cat > "$G/dump/padbt/pre.sh" <<'EOF'
#!/bin/sh
mkdir -p /dump/spikebt; chmod 700 /dump/spikebt; rm -f /dump/spikebt/demo.sock
/usr/local/spikebt/spikebt --backend=demo --socket=/dump/spikebt/demo.sock \
    --state=/dump/spikebt/demo-state.json >> /dump/spikebt/helper.log 2>&1 &
t=0; while [ ! -S /dump/spikebt/demo.sock ] && [ $t -lt 30 ]; do sleep 1; t=$((t+1)); done
EOF
chmod 755 "$G/dump/padbt/pre.sh"
rm -f "$G"/dump/{scenes.cfg,picture.cfg,speaker.cfg,speaker.sh,pad_imageset.state,pad_picture.state,mode.log}
cp "$RIG/modes/sdk/ports/godzilla_pro-1.17.port" "$G/dump/game.port"
# addresses: Godzilla Pro 1.17.0's own import slots
case "+${PADBT_WITH:-}+" in *+themes+*)
    printf 'only\ngot\tfopen64\t0x006d942c\ngot\teglSwapBuffers\t0x006d98e8\nsetting\t0xfade0018\t2\nscene\tcac32730af42b9d26d26c4bb6e667b07da53113e/scene.radium\t2\tnone.radium\n' > "$G/dump/scenes.cfg" ;; esac
case "+${PADBT_WITH:-}+" in *+picture+*)
    printf 'only\ngot\tglShaderSource\t0x006d9ab0\ngot\tglLinkProgram\t0x006d9c84\ngot\tglUseProgram\t0x006d95b8\ngot\teglSwapBuffers\t0x006d98e8\nsetting\tbrightness\t0x006d942c\t800\t1000\t1200\nforce\tbrightness\t%s\n' "${PADBT_BRIGHT:-2}" > "$G/dump/picture.cfg" ;; esac
case "+${PADBT_WITH:-}+" in *+speaker+*)
    printf 'only\nfifo /dump/padspk.fifo\nstate /dump/padspk.state\nname Godzilla\nscreen\n' > "$G/dump/speaker.cfg"
    cp "$RIG/../../pinball_decryptor/resources/speaker/speaker.sh" "$G/dump/speaker.sh"; chmod 755 "$G/dump/speaker.sh" ;; esac
cp "${PADBT_RUNTIME:-$RIG/modes/sdk/prebuilt/mode.so}" "$G/lib/padbt_mode.so"
sha256sum "$G/lib/padbt_mode.so" > "$JOB_OUT/runtime.txt"
export PAD_MODE_SO=/lib/padbt_mode.so:/usr/local/spikebt/menu.so PAD_CARD_MODES=0
export PAD_PREGAME=/dump/padbt/pre.sh SPIKEBT_BACKEND=demo
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-600}" || { cp "$G/tmp/spikebt-game.log" "$G/dump/spikebt/helper.log" "$JOB_OUT/" 2>/dev/null; job_fail "$JOB_WHY"; }
job_sleep 6
job_shot "$JOB_OUT/00_attract.png"
for m in /proc/[0-9]*/maps; do
    if grep -q 'spikebt/menu.so' "$m" 2>/dev/null; then
        echo "pid ${m%/maps}: $(grep -o '/[^ ]*\.so' "$m" | sort -u | grep -v '^/lib/\|^/usr/lib/' | tr '\n' ' ')"
    fi
done > "$JOB_OUT/game_maps.txt" 2>&1
cp "$G/tmp/spikebt-game.log" "$JOB_OUT/" 2>/dev/null
sw() { awk -v n="$1" '!/^#/ && toupper($0) ~ n {print $1; exit}' "$LIST"; }
SEL=$(sw "SERVICE SELECT"); PLUS=$(sw "SERVICE PLUS"); MINUS=$(sw "SERVICE MINUS"); BACK=$(sw "SERVICE BACK")
LF=$(sw "LEFT FLIPPER BUTTON"); RF=$(sw "RIGHT FLIPPER BUTTON"); ACT=$(sw "ACTION BUTTON"); START=$(sw "START BUTTON")
job_say "switches: select=$SEL plus=$PLUS minus=$MINUS back=$BACK lf=$LF rf=$RF action=$ACT start=$START"
[ -n "$SEL" ] && [ -n "$MINUS" ] || job_fail "no switch numbers: the presses would go nowhere"
press() { python3 "$RIG/swpoke.py" "$1" "${3:-300}" > /dev/null 2>&1 < /dev/null; job_sleep "${2:-2}"; }
n=0
SEQ=${PADBT_SEQ:-SEL_SEL_MINUS_SEL}
for tok in ${SEQ//_/ }; do
    n=$((n+1))
    case "$tok" in
        SEL) press "$SEL" 3 ;; PLUS) press "$PLUS" ;; MINUS) press "$MINUS" ;; BACK) press "$BACK" ;;
        LF) press "$LF" 2 300 ;; RF) press "$RF" 2 300 ;; ACT) press "$ACT" 3 ;; START) press "$START" 4 ;;
        LFH) press "$LF" 4 2500 ;; ACTH) press "$ACT" 3 1500 ;;
        w*) job_sleep "${tok#w}" ;;
        *) job_say "unknown token $tok" ;;
    esac
    job_shot "$JOB_OUT/$(printf %02d "$n")_$tok.png"
done
cp "$G/tmp/spikebt-game.log" "$G/dump/spikebt/helper.log" "$JOB_OUT/" 2>/dev/null
grep -rah "spikebt:" "$JOB_OUT/watch.log" "$G/dump" "$G/tmp" "${PAD_SLOTDIR:-$PAD_HOME}" --include='*.log' 2>/dev/null | sort | uniq -c > "$JOB_OUT/spikebt_lines.txt"
cp "$G/dump/mode.log" "$JOB_OUT/mode.log" 2>/dev/null
rm -rf "$G/usr/local/spikebt" "$G/dump/padbt" "$G/lib/padbt_mode.so" "$G"/dump/{scenes.cfg,picture.cfg,speaker.cfg,speaker.sh,game.port}
for w in themes:"image sets: armed" picture:"picture: \(armed\|every\)" speaker:"speaker: armed"; do
    case "+${PADBT_WITH:-}+" in *+${w%%:*}+*) grep -qa "${w#*:}" "$JOB_OUT/mode.log" || job_fail "${w%%:*} did not arm: the run proves nothing" ;; esac
done
grep -q 'spikebt/menu.so' "$JOB_OUT/game_maps.txt" || job_fail "his menu.so was not loaded into the game"
said=$(grep -ah 'menu hooks armed' "$JOB_OUT/spikebt_lines.txt" 2>/dev/null | head -1)
[ -n "$said" ] || said=$(grep -ah 'spikebt:.*unchanged' "$JOB_OUT/spikebt_lines.txt" 2>/dev/null | head -1)
job_say "his menu said: ${said:-nothing}"
case "$said" in
    *"menu hooks armed"*) job_pass "ARMED attract=${JOB_ATTRACT_S}s shots=$n" ;;
    *unchanged*) [ -n "${PADBT_EXPECT_DECLINE:-}" ] && job_pass "DECLINED (expected) ${said#*spikebt: }" || job_fail "DECLINED ${said#*spikebt: }" ;;
    *) job_fail "his menu wrote no verdict on the game" ;;
esac
