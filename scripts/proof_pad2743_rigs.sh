#!/bin/bash
# proof_pad2743_rigs.sh <title> <out dir> - the ball save block on a Spooky, BoF or American Pinball game's rig (one slot, hidden, muted),
# as root in PAD-Runtime. <title>: looney labyrinth dune winchester bonjovi (Godot; BoF needs BOF_KEYS in the environment), h78 ultraman tcm
# ed scooby bj (Unity), rm ac ap (P-ROC), queen predator (Pinball Brothers), dp (Dutch). One ball plays proof_pad2743.py's mode: a save (its light sampled on the board itself), a drain in
# it, one that the player launches and that ends at one ball, one kept, stopped and run out, then a drain nothing saves.
set -u
TITLE=$1; O=$2; WHO=PAD-2743
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; SP=$W/tools/spooky_emu
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images"; S=$I/Spooky; MK=mkspkmodes; KIND=godot
case $TITLE in
    looney) LABEL=legends_of_tera-2025.10.08; UPD=$S/2025.10.08.looney ;;
    labyrinth) KIND=bof; LABEL=labyrinth-2026.01.30; UPD=$I/BoF/lab.fun ;;
    dune) KIND=bof; LABEL=dune-2026.11.10; UPD=$I/BoF/dune.fun ;;
    winchester) KIND=bof; LABEL=winchester-2026.04.29; UPD=$I/BoF/winchester.fun ;;
    bonjovi) KIND=bof; LABEL=bonjovi-2026.10.01; UPD=$I/BoF/bon-jovi_2026.10.01.fun ;;
    h78) KIND=unity; UPD=$S/code_H78.pkg; LABEL=halloween_78-1.18.1 ;;
    ultraman) KIND=unity; UPD=$S/code_UM.pkg; LABEL=ultraman-1.18 ;;
    tcm) KIND=unity; UPD=$S/tcm-1_00.pkg; LABEL=texas_chainsaw-1.00 ;;
    ed) KIND=unity; UPD=$S/2026.07.15.ed; LABEL=evil_dead-2026.07.15 ;;
    scooby) KIND=unity; UPD=$S/v2025.12.01.09.scooby; LABEL=scooby_doo-2025.12.01.09 ;;
    bj) KIND=unity; UPD=$S/v2026.09.15.11.beetlejuice; LABEL=beetlejuice-2026.09.15.11 ;;
    rm) KIND=proc; LABEL=rick_and_morty-2022.09.02; UPD=$S/rm-gamecode-20220902.pkg ;;
    ac) KIND=proc; LABEL=alice_cooper-1.1.0.5; UPD=$S/ac-gamecode.pkg ;;
    queen) KIND=pbio; LABEL=queen-2.1G; UPD="$I/Pinball Brothers/pbq0210G.upd" ;;
    predator) KIND=pb; LABEL=predator-1.0.1; UPD=$(ls "$I/Pinball Brothers"/pbpp_*1*0*1* | head -1) ;;
    # Dutch: the build watch.sh left in the rig's cache (its disk image is 120 GB unpacked)
    dp) KIND=dp; LABEL=big_lebowski-1.15; UPD="${DP_IMG:-/mnt/e/D-drive backup 2026-12-23/Pinball/TBL/justin_img/TBL_justin_113_v10.img}"; UPD2="$I/Dutch Pinball/TBL-v1.15.zip" ;;
    ap) KIND=ap; LABEL=houdini-21.10.25; UPD=$I/AP/houdini-gamecode_21.10.25.pkg ;;
esac
[ $KIND = bof ] && MK=mkbofmodes; case $KIND in pb*) MK=mkpbmodes ;; esac; case $KIND in ap|dp) MK=mkprocmodes ;; esac
rm -rf "$O"; mkdir -p "$O"
say() { echo "$(date +%H:%M:%S) $*"; }
python3 - "$W" $MK "$LABEL" "$O" > "$O/stage.txt" 2>&1 <<'PY' || { cat "$O/stage.txt"; exit 1; }
import json, os, sys
root, maker, label, out = sys.argv[1:]
for p in (("tools", "bof_emu", "modes"), ("tools", "proc_modes"), ("tools", "spooky_emu", "modes"),
          ("tools", "spooky_emu", "modes", "proc"), ()):
    sys.path.insert(0, os.path.join(root, *p))
import proof_pad2743 as PV, proof_spkblocks as PS
sys.path.insert(0, os.path.join(root, "tools", "pb_modes"))
mk = __import__(maker)
port = mk.load_port(label)
if maker == "mkpbmodes":
    import pbblocks
    from proof_pbmodes_keys import picks
    ids = port["switch_ids"]
    sp = dict(zip("ABCD", picks(port)[0]))
    src, pad = os.path.join(out, "src"), os.path.join(out, "pad")
    PV.write(src, PV.program(sp["A"], sp["B"], sp["C"], sp["D"], pbblocks.SAVE_OPTS), label.split("-")[0])
    os.makedirs(pad)
    mk.build_cfg(src, port, pad)
    with open(os.path.join(out, "vars"), "w", newline="\n") as f:
        f.write("OPTS='%s'\nLIGHTS=own\n" % " ".join(pbblocks.SAVE_OPTS) + "".join("%s=%s\n" % (k, ids[sp[k]]) for k in "ABCD"))
    sys.exit(0)
sp = PS.spots(port)
S = getattr(mk, "spk", None) or __import__("mkspkmodes").spk
opts = S().SAVE_OPTS.get(S()._engine(port), ())
src, pad = os.path.join(out, "src"), os.path.join(out, "pad")
prog = PV.program(sp["A"], sp["B"], sp["C"], sp["D"], opts)
PV.write(src, prog, port.get("game") or label)
problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(src, port)[1]
if problems:
    sys.exit("\n".join(problems))
mk.stage(src, pad, port)
ids = {} if port.get("engine") == "proc" or maker == "mkprocmodes" else port.get("switch_ids") or {}      # a P-ROC rig takes the names
sys.path.insert(0, os.path.join(root))
from pinball_decryptor.core import ball_save
with open(os.path.join(out, "vars"), "w", newline="\n") as f:
    f.write("OPTS='%s'\nLIGHTS='%s'\n" % (" ".join(opts), "|".join(ball_save.inserts(list(port.get("lamps") or port.get("lamp_ids") or ())))))
    for k in "ABCD":
        f.write("%s='%s'\n" % (k, ids.get(sp[k], sp[k])))
    for k in ("start", "coin", "coin_1", "launch"):
        f.write("SW_%s='%s'\n" % (k, ids.get(k, "")))
PY
. "$O/vars"
R=; for k in $(seq 5400); do R=$(bash "$L" take --any "$WHO" "ball save $TITLE" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$R" ] && break; sleep 2; done
[ -n "$R" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$R PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$O/pad PADMODES_DIR=$O/pad BOF_TITLE=$TITLE BOF_PAD_OVERLAY=$O/pad
case $KIND in
    godot|unity) T=$SP; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log; [ $KIND = unity ] && LOG=$SPK_RIG/logs/padunity.log
        sw() { python3 "$T/sw.py" "$@" > /dev/null 2>&1; }; tap() { sw "$1" pulse "${2:-150}"; }
        leds() { python3 "$T/spkctl.py" leds 2>/dev/null; }
        go() { case $1 in coin) sw coin; [ $KIND = godot ] && tap "$SW_coin" ;; start) sw start; [ -n "$SW_start" ] && tap "$SW_start" 200 ;; plunge) sw launch; sw plunge ;; drain) sw drain ;; esac; } ;;
    bof) T=$W/tools/bof_emu; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
        tap() { bash "$T/ctl.sh" tap "$1" "${2:-150}" > /dev/null 2>&1; }
        leds() { bash "$T/ctl.sh" leds 2>/dev/null; }
        go() { case $1 in coin) tap "$SW_coin_1" ;; start) tap "$SW_start" 200 ;; plunge) [ -n "$SW_launch" ] && { tap "$SW_launch" 200; sleep 1; }; bash "$T/ctl.sh" plunge > /dev/null 2>&1 ;; drain) bash "$T/ctl.sh" drain > /dev/null 2>&1 ;; esac; } ;;
    proc) T=$SP; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; GD=code; LB=launchBallButton; [ $TITLE = rm ] && { GD=RickAndMorty; LB=launchBall; }
        LOG=$SPP_RIG/game/$GD/pad/padmodes.log
        tap() { bash "$T/proc/sw.sh" tap "$1" "${2:-150}" > /dev/null 2>&1; }
        leds() { :; }
        go() { case $1 in coin) tap coin1 ;; start) tap startButton 200 ;; plunge) tap $LB 200 ;; drain) bash "$T/proc/sw.sh" drain > /dev/null 2>&1 ;; esac; } ;;
    pbio|pb) export PADVM_DIR=$O/pad; T=$W/tools/${KIND}_emu
        if [ $KIND = pb ]; then . "$T/pbpath.sh"; LOG=$PB_RIG/vm/padvm.log; cab() { python3 -c "import sys; sys.path.insert(0, '$T'); import pbtitles as t; print(t.TITLES['predator']['cabinet']['$1'])"; }; SW_coin=$(cab coin); SW_start=$(cab start)
        else . "$T/pbiopath.sh"; LOG=$PBIO_RIG/vm/padvm.log; SW_coin=82; SW_start=75; fi
        tap() { bash "$T/ctl.sh" tap "$1" > /dev/null 2>&1; }
        leds() { :; }
        go() { case $1 in coin) for _ in 1 2 3 4; do tap $SW_coin; sleep 1.2; done ;; start) tap $SW_start ;; *) bash "$T/ctl.sh" "$1" > /dev/null 2>&1 ;; esac; } ;;
    dp) T=$W/tools/dp_emu; export PADMODES_DIR=$O/pad/modes; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log
        tap() { (cd "$T" && python3 sw.py "$1" tap "${2:-150}") > /dev/null 2>&1; }
        leds() { :; }
        go() { case $1 in coin) tap credit1 ;; start) tap startButton 200 ;; plunge) tap launchButton 200; sleep 1; tap shooterLaneExit ;;
            drain) for k in 1 2 3 4 5 6; do tap trough$k 120; done ;; esac; } ;;      # they rest closed: all six let go is every ball home
    ap) T=$W/tools/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log
        tap() { (cd "$T" && python3 sw.py "$1" tap "${2:-150}") > /dev/null 2>&1; }
        leds() { :; }
        go() { case $1 in coin) tap coin1; sleep 0.5; tap coin1 ;; start) tap startButton 200 ;; *) bash "$T/ctl.sh" "$1" > /dev/null 2>&1 ;; esac; } ;;
esac
( while sleep 60; do bash "$L" use "$R" "$WHO" "ball save $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
WP=; LS=
off() {
    kill $KEEP $LS $WP; cp "$LOG" "$O/pad.log"; bash "$T/killgame.sh"; [ $KIND = proc ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"
    bash "$L" release "$R" "$WHO"; rm -rf "$O/pad"
}
trap 'off > /dev/null 2>&1' EXIT
n() { local c; c=$(grep -acE "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
FAILED=0
want() {                                  # want <seconds> <text> [<count before>]: a line of the log
    local i k=${3:-0}
    for i in $(seq $(($1 * 5))); do [ "$(n "$2")" -gt "$k" ] && { say "  ok: $(grep -aE "$2" "$LOG" | tail -1 | cut -c1-150)"; return 0; }; sleep 0.2; done
    say "  MISSING: $2"; FAILED=$((FAILED + 1)); return 1
}
drains() {                                # until the game says it saved a ball, or 6 tries
    local k c; c=$(n 'ball [0-9]+ saved'); for k in 1 2 3 4 5 6; do go drain; for _ in 1 2 3 4 5; do [ "$(n 'ball [0-9]+ saved')" -gt "$c" ] && return 0; sleep 0.3; done; done
}
{
rm -f "$LOG"; [ $KIND = proc ] && rm -f "$SPP_RIG/ns.pid"
say "rig $R, booting $TITLE ($KIND), light $LIGHTS, options: $OPTS"
timeout 1500 bash "$T/watch.sh" "$UPD" ${UPD2:+"$UPD2"} > "$O/boot.out" 2>&1 < /dev/null & WP=$!
up() { [ "$(n 'PadModes joined|PadRuntime added|joined the game')" -gt 0 ] || { case $KIND in pb*) grep -q "running=1\|attract" "$O/boot.out" ;; *) false ;; esac; }; }
for k in $(seq 900); do up && break; sleep 1; done
up || { say "FAIL boot: $(tail -3 "$O/boot.out")"; exit 3; }
sleep 18
UP='game event ball_start|ball_start(ed)? \(|ball starting|ball [0-9]+ of player'
for k in $(seq 24); do go coin; sleep 1.5; go start; sleep 6; [ "$(n "$UP")" -gt 0 ] && break; done
[ "$TITLE" = scooby ] && { sleep 3; sw launch; sleep 3; sw launch; }      # its character select waits for Launch
say "a ball is up after $k Start(s)"; sleep 4; go plunge; sleep 4
( while :; do echo "$(date +%s.%N) $(leds | tr -d '\n ')"; sleep 0.06; done ) > "$O/leds.txt" 2>/dev/null & LS=$!
for k in 1 2 3 4 5; do tap "$B" 150; sleep 0.3; [ $k -lt 2 ] && tap "$D"; sleep 3; done     # the game's own save runs out, the ball hits something
sleep 6; go plunge
for k in $(seq 30); do grep -aE 'SAV: ball save [0-9]+ s|ball save of SAV over' "$LOG" | tail -1 | grep -q over && break; sleep 1; done
say "== a save runs its time"
c=$(n 'its time is up'); s=$(n 'ball save 8 s, flashing its last 3000 ms, grace 2000 ms'); i=$(n 'the light is on'); b=$(n 'the light blinks'); o=$(n 'the light is out')
tap "$A"; want 4 'ball save 8 s, flashing its last 3000 ms, grace 2000 ms' "$s"; want 3 'the light is on' "$i"
want 7 'the light blinks' "$b"; want 5 'the light is out' "$o"; want 5 'its time is up' "$c"
say "== a drain in it"
c=$(n 'ball 1 saved'); tap "$A"; sleep 0.8; drains; want 8 'ball save of SAV: ball 1 saved' "$c"; want 2 'SAV says: a ball was saved'
want 12 'its time is up' "$(n 'its time is up')"; sleep 4; go plunge; sleep 3; tap "$D"; sleep 1
say "== at most one, by hand where offered"
a=$(n 'at most 1 saved'); for k in 1 2 3 4 5 6; do [ "$(n 'at most 1 saved')" -gt "$a" ] && break; [ $k -gt 1 ] && { sleep 5; go plunge; sleep 2; }; tap "$B"; sleep 0.5; done     # a ball that ended meanwhile: the next one
c=$(n 'ball 1 saved'); sleep 0.4; drains; want 8 'ball 1 saved' "$c"; want 3 'its limit is reached'
case " $OPTS " in *" launch "*) want 14 'the ball waits in the lane for the player'; sleep 4
    [ "$(n 'the player launched it')" = 0 ] && say "  ok: it still waits 4 s later" || { say "  WRONG: it left by itself"; FAILED=$((FAILED + 1)); }
    go plunge; want 8 'the player launched it' ;; *) sleep 5; go plunge ;; esac
sleep 3
say "== kept, stopped"
tap "$C"; want 4 'one is running with .* kept as it is'; sleep 1; c=$(n 'the light blinks'); d=$(n 'its time is up')
tap "$D"; want 4 'ball save stopped: (3000|29..) ms of its light left'; want 3 'the light blinks' "$c"; want 9 'its time is up' "$d"
say "== a drain nothing saves"
for k in 1 2 3 4 5 6 7 8; do tap "$D"; sleep 3; done      # the game gives a ball it launched its own save
c=$(n 'ball 1 saved'); e=$(n "$UP"); s=$(n 'game event ball_saved')
where() { case $KIND in godot|unity) python3 "$T/sw.py" --state 2>/dev/null | grep balls: ;; bof) bash "$T/status.sh" 2>/dev/null | grep -o '"balls": {[^}]*}' ;; esac; }
for k in 1 2 3 4 5 6; do say "  $(where)"; [ $k -gt 1 ] && { go plunge; sleep 8; }; go drain; sleep 6; [ "$(n "$UP")" -gt "$e" ] && break; done
for k in $(seq 90); do [ "$(n "$UP")" -gt "$e" ] && break; sleep 1; done
[ "$(n "$UP")" -gt "$e" ] && [ "$(n 'game event ball_saved')" = "$s" ] && say "  ok: the ball ended, the next one is up" || { say "  WRONG: no ball end ($(n "$UP") of $e, saved $(n 'game event ball_saved') of $s)"; FAILED=$((FAILED + 1)); }
grep -aE "a block failed|SCRIPT ERROR|Exception|Traceback" "$LOG" | head -3
say "PROOF OVER $TITLE: $FAILED missing"
}
