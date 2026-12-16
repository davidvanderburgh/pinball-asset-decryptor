#!/bin/bash
# PAD-2187 emulator proof: Offline Insider (padagent) against Godzilla 1.17, the build whose game reworked how it
# sends its Insider game sessions (kept, and sent again until an answer is usable) and that shipped a newer conagent.
#
#   PAD_SLOT=N JOB_OUT=/mnt/c/tmp/PAD-2187/j1 KIT=<dir> bash scripts/proof_pad2187_job.sh godzilla_pro-1.17 <card>
#
# <card>: a card the app wrote with Offline Insider on. KIT: its /usr/local/padinsider (padagent, padinsider.cfg,
# achievements.json, properties.txt) copied off that card's system partition - the rig's slot root is the rig's
# own system, not the card's, and the rig never runs conagent_monitor, so the agent is started the way S95game
# starts conagent, in the slot's chroot before the game (PAD_PREGAME). The game opens its agent socket only on a
# machine set up for Insider (its store /dev/mmcblk2p1 and the accepted terms /connectivity/EULA; PAD-2091), so
# the pre-game step makes both.
#
# Then: attract, coins, Start, the Home Team roster (left flipper) and Action, the ball launched, three balls each
# ended by the tilt (switch 38 three times) and a drain, and 90 s after game over. Kept in JOB_OUT: padagent.log
# (every frame in and out), game.log (the game's own connectivity log: 1.17's session resends say so there), the
# store, frames.
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
KIT=${KIT:-/mnt/c/tmp/PAD-2187/padinsider}
job_begin "$1" "$2"
# stage into the MOUNTED slot: an idle slot is unmounted, and files put in its bare mountpoint vanish under the
# overlay when the run mounts it
[ -n "${PAD_SLOT:-}" ] && ! mountpoint -q "$ROOT" && { bash "$RIG/slot.sh" up "$PAD_SLOT" > /dev/null || job_fail "slot $PAD_SLOT would not mount"; }
# FRESH_NV=1: the game's stored settings set aside (kept in JOB_OUT/nv_before.tgz), so it boots on the card's
# defaults - a stored Home Team setting of 0 (stock) outranks the 2 the app's build makes the default
if [ "${FRESH_NV:-0}" = 1 ]; then
    G=${1%%-*}
    tar -C "$ROOT/data" -czf "$JOB_OUT/nv_before.tgz" "nvram-$G.bin" "nv/$G" 2>/dev/null
    rm -rf "$ROOT/data/nvram-$G.bin" "$ROOT/data/nv/$G"
    job_say "stored settings of $G set aside"
fi
A=$DUMP/pad2187
mkdir -p "$A" "$DUMP/log/connectivity"
cp "$KIT/padagent" "$KIT/padinsider.cfg" "$KIT/achievements.json" "$KIT/properties.txt" "$A/"
chmod 755 "$A/padagent"
[ "${CLEAN:-1}" = 1 ] && rm -rf "$DUMP/pad_insider"
rm -f "$DUMP/log/connectivity/padagent.log" "$DUMP/log/connectivity/padagent.log.bak" "$A/pregame.ran"
cat > "$A/pregame.sh" <<'EOF'
#!/bin/sh
# start the stand-in agent the way S95game starts conagent (PAD-2187 proof)
mkdir -p /dump/log/connectivity /connectivity
[ -e /dev/mmcblk2p1 ] || : > /dev/mmcblk2p1
[ -e /connectivity/EULA ] || echo accepted > /connectivity/EULA
date > /dump/pad2187/pregame.ran
/dump/pad2187/padagent -v -c /dump/pad2187 > /dump/pad2187/agent.out 2>&1 &
echo started >> /dump/pad2187/pregame.ran
EOF
export PAD_PREGAME=/dump/pad2187/pregame.sh
AL=$DUMP/log/connectivity/padagent.log
job_boot
job_wait_attract 600 || job_fail "$JOB_WHY"
job_wait_log "$AL" "picked protocol" 90 || job_say "no protocol line yet: $JOB_WHY"
job_sleep 45
job_say "agent: $(grep -ac . "$AL") lines; $(grep -a -m1 'picked protocol' "$AL" | cut -c1-120)"
job_shot "$JOB_OUT/1_attract.png"
python3 "$RIG/plunge.py" coin 4 > /dev/null 2>&1 < /dev/null
job_sleep 2
job_press 36; job_sleep 4                    # Start: the language pick first
job_shot "$JOB_OUT/2_language.png"
job_press 34; job_sleep 4                    # Action: language kept; with the Home Team on, the start menu
job_shot "$JOB_OUT/2_start.png"
job_press 60 4000; job_sleep 2               # left flipper held: the Home Team roster
job_shot "$JOB_OUT/3_roster.png"
job_press 34; job_sleep 4                    # Action: the player picked
job_shot "$JOB_OUT/4_action.png"
# with the game online (PAD-2187: a model code the game takes) the start menu waits on a NO USER SELECTED
# dialog: SELECT USER / PLAY WITHOUT LOGGING IN. Look at both, then play without logging in.
job_press 34; job_sleep 3; job_shot "$JOB_OUT/4b_select_user.png"
job_press 60 150; job_sleep 2; job_shot "$JOB_OUT/4c_left.png"
job_press 59 150; job_sleep 2; job_shot "$JOB_OUT/4d_right.png"
job_press 36; job_sleep 3; job_shot "$JOB_OUT/4e_start.png"
job_press 59 150; job_sleep 2; job_press 34; job_sleep 6; job_shot "$JOB_OUT/4f_play_without.png"
if ! python3 "$RIG/plunge.py" plunge > "$JOB_OUT/plunge1.txt" 2>&1 < /dev/null; then
    job_say "no ball after the login walk: Start again"
    job_press 36; job_sleep 6
    python3 "$RIG/plunge.py" plunge >> "$JOB_OUT/plunge1.txt" 2>&1 < /dev/null || job_say "still no ball"
fi
job_shot "$JOB_OUT/5_ball1.png"
for b in 1 2 3; do
    job_sleep 15
    for i in 1 2 3; do job_press 38 120; job_sleep 4.5; done
    job_sleep 3
    python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null
    job_sleep 12
    job_shot "$JOB_OUT/6_after_ball$b.png"
    job_say "ball $b tilted; agent $(grep -ac . "$AL") lines"
    [ "$b" -lt 3 ] && python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null
done
job_sleep 90
job_shot "$JOB_OUT/7_over.png"
cp "$AL" "$JOB_OUT/padagent.log" 2>/dev/null
cp "$DUMP/log/connectivity/game.log" "$JOB_OUT/game.log" 2>/dev/null
cp "$A/agent.out" "$A/pregame.ran" "$JOB_OUT/" 2>/dev/null
cp -r "$DUMP/pad_insider" "$JOB_OUT/store" 2>/dev/null
grep -aq "picked protocol" "$AL" || job_fail "padagent never agreed a protocol with the game"
job_pass "padagent: $(grep -ac . "$AL") lines; $(grep -a -m1 'picked protocol' "$AL" | cut -c1-80)"
