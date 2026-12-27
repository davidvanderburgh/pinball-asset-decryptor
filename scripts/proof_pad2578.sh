#!/bin/bash
# PAD-2578 rig proof, captions word by word: proof_pad2578.sh <stage dir> <out dir> <name> [<seconds of play>]
# (root, PAD-Runtime; hidden, muted). <stage dir> is proof_pad2489_stage.py's. The words are the sound files' names with
# a time for each word; rec.mp4 is the game's screen at real speed.
R=$(cd "$(dirname "$0")/.." && pwd); S=$1; OUT=$2/$3; n=$3; PLAY=${4:-60}
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images"; P=$R/tools; VRE=
case $n in
    ap_houdini)     F=/var/tmp/pad_ap/cache/houdini_21.10.25; G="$I/AP/houdini-gamecode_21.10.25.pkg" ;;
    ap_hotwheels)   F=/var/tmp/pad_ap/cache/hotwheels_21.10.24; G="$I/AP/hotwheels-gamecode_21.10.24.pkg" ;;
    spooky_rm)      F=/var/tmp/pad_spkproc/cache/rm_20220902; G="$I/Spooky/rm-gamecode-20220902.pkg" ;;
    spooky_ac)      F=/var/tmp/pad_spkproc/cache/ac_1.1.0.5; G="$I/Spooky/ac-gamecode.pkg" ;;
    dp_tbl)         VRE=.; F="/var/tmp/pad_dp/cache/TBL_justin_113_v10+TBL-v1.15/1.15"; F="$F:${F%/*}"
                    G="${I%/images}/TBL/justin_img/TBL_justin_113_v10.img|$I/Dutch Pinball/TBL-v1.15.zip" ;;
    spooky_h78)     VRE=.; F=/var/tmp/pad_spooky/cache/h78_v118/assets; G="$I/Spooky/code_H78.pkg" ;;
    spooky_bj)      VRE=.; F=$P/spooky_emu/modes/ports/beetlejuice-2026.09.15.11.json; G="$I/Spooky/v2026.09.15.11.beetlejuice" ;;
    spooky_lt)      F=$(ls "$P"/spooky_emu/modes/ports/legends_of_tera*.json | tail -1); G=${LT:-$(ls "$I"/Spooky/*tera* "$I"/Spooky/*.looney* 2>/dev/null | tail -1)} ;;
    bof_winchester) F=$P/bof_emu/modes/ports/winchester-2026.04.29.json; G="$I/BoF/winchester.fun" ;;
    pb_predator)    VRE=.; F=/var/tmp/pad_pb/cache/predator_1_0_1-028700ac; G="$I/Pinball Brothers/pbpp_predator_game_1_0_1.upd" ;;
    pb_queen)       VRE=.; F=/var/tmp/pad_pbio/cache; G="$I/Pinball Brothers/pbq0210G.upd" ;;
esac
W=/var/tmp/PAD-2578; D=$W/stage/$n; mkdir -p "$W/stage" "$OUT"; rm -rf "$D"; cp -r "$S/$n" "$W/stage/"; : > "$W/$n.words"
export VOICE_RE=$VRE TIMED=1 WORDS_FROM=$F REC=1 ONCE=1 SHOTS=${SHOTS:-4} PROOF_WHO=PAD-2578
case $F in *.json) python3 "$R/scripts/proof_pad2489_words.py" "$W/$n.words" "$F"; WORDS_FROM= ;; esac
cd /; bash "$R/scripts/proof_pad2489.sh" "$D" "$G" "$W/$n.words" "$PLAY"; echo "RC=$?"
cp "$D"/*.{png,txt,log,out,cfg,mp4} "$OUT/" 2>/dev/null; rm -rf "$D"
echo ALLDONE
