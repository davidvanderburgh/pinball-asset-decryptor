#!/bin/bash
# padselect_stores_test.sh - PAD-2500: an image's own settings and high scores on a JJP
# (padselect.sh) and a BoF (padselect_bof.sh) multi-boot, driven whole: a fake menu, and
# a fake mount that puts a link where the bind would be, so what the "game" finds in the
# shared folder is what it would find on the machine.  A "boot" takes the binds away
# first, as a power-off does.
#   padselect_stores_test.sh
CS=$(cd "$(dirname "$0")/.." && pwd)
FAILS=0; OKS=0; CASE=
ok() { OKS=$((OKS + 1)); }
bad() { FAILS=$((FAILS + 1)); echo "FAIL [$MK $CASE] $*"; }
is() { if [ "$1" = "$2" ]; then ok; else bad "$3: '$1', not '$2'"; fi; }
has() { if grep -q "$1" "$W/out"; then ok; else bad "no '$1' in the log"; tail -n 8 "$W/out"; fi; }

# ---- the two launchers carry the same routine
block() { sed -n '/^# >>> own settings and scores/,/^# <<< own settings and scores/p' "$1"; }
MK=both CASE=same
[ "$(block "$CS/padselect.sh" | wc -l)" -gt 100 ] || bad "no block"
if [ "$(block "$CS/padselect.sh")" = "$(block "$CS/padselect_bof.sh")" ]; then ok
else bad "the routine differs between padselect.sh and padselect_bof.sh"; fi

fakes() {
    cat > "$W/mount" <<'EOS'
#!/bin/sh
[ "$1" = --bind ] || exit 0
[ "$FAKE_NOBIND" = "$3" ] && exit 32
case "$3" in */updater.sh) exit 0 ;; esac
mv "$3" "$3.under" && ln -s "$2" "$3" && echo "x $3 y" >> "$W/mounts"
EOS
    cat > "$W/umount" <<'EOS'
#!/bin/sh
[ -L "$1" ] || exit 1
rm "$1"; mv "$1.under" "$1"
grep -v "^x $1 y" "$W/mounts" > "$W/mounts.n"; mv "$W/mounts.n" "$W/mounts"
EOS
    cat > "$W/sel" <<'EOS'
#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = "--out" ] && out=$2; shift; done
echo "$FAKE_IDX" > "$out"
EOS
    chmod 755 "$W/mount" "$W/umount" "$W/sel"
    : > "$W/mounts"
    export W PADSELECT_MOUNT="$W/mount" PADSELECT_UMOUNT="$W/umount" PADSELECT_PROCMOUNTS="$W/mounts"
}
off() { local m; while m=$(awk '{ print $2; exit }' "$W/mounts"); [ -n "$m" ]; do "$W/umount" "$m" || break; done; }

# ---- one maker's machine: set_* write what a game would, get_* read it back
jjp_new() {
    G=$W/gen1; P=$W/perm; VF=$P/vf; ST=$P/padstore
    mkdir -p "$G/Game/" "$G/scripts" "$G/padselect" "$W/temp" "$VF/adj" "$VF/misc/photos" "$VF/info" "$P/padmodes" \
        "$W/multi/jjpe/gen1/Game" "$W/multi/img2/Game"
    echo 'export GAMENAME=Game' > "$G/setenv.sh"
    : > "$G/Game/game"; : > "$W/multi/jjpe/gen1/Game/game"; : > "$W/multi/img2/Game/game"
    printf '{\n  "json_schema_version": 1,\n  "coil":\n  [\n    {\n      "name": "Left",\n      "filename": "odd coil",\n      "subhead": "X",\n      "valtype": "I"\n    }\n  ],\n  "system":\n  [\n    {\n      "name": "Balls",\n      "filename": "ballspergame",\n      "subhead": "GENERAL",\n      "valtype": "I"\n    }\n  ]\n}\n' > "$VF/info/adj_info.json"
    CONF=$G/padselect/images.conf
    IMG1='image=rootA|A'; IMG2='image=rootB|B'; IMG3='image=rootB:img2|C'
}
jjp_boot() {
    off
    ln -sfn "$P/vf" "$G/Game/vf"
    FAKE_IDX=$1 JJPEDIR=$G GAMENAME= GAMEDIR= PADSELECT_BIN=$W/sel PADSELECT_TEMP=$W/temp PADSELECT_PERM=$P \
        PADSELECT_MULTI=$W/multi PADSELECT_RUNDIR=$W/run PADSELECT_CHOWN=true PADSELECT_PACTL=none \
        $SH "$CS/padselect.sh" > "$W/out" 2>&1
    is "$?" 0 "exit"
    VFG=$G/Game/vf
}
jjp_set() { case "$1" in
    score) echo "$2" > "$VFG/misc/high_scores2"; echo "$2" > "$VFG/misc/songchamp"; echo "$2" > "$VFG/misc/photos/p" ;;
    diff) echo "$2" > "$VFG/adj/ballspergame" ;;
    vol) echo "$2" > "$VFG/adj/mastervol"; echo "$2" > "$VFG/adj/odd coil"; echo "$2" > "$VFG/misc/dtzfile" ;;
    mode) echo "$2" > "$P/padmodes/a.scores" ;;
    esac; }
jjp_get() { case "$1" in
    score) cat "$VFG/misc/high_scores2" "$VFG/misc/songchamp" "$VFG/misc/photos/p" | sort -u | tr '\n' ' ' ;;
    diff) cat "$VFG/adj/ballspergame" ;;
    vol) cat "$VFG/adj/mastervol" "$VFG/adj/odd coil" "$VFG/misc/dtzfile" | sort -u | tr '\n' ' ' ;;
    mode) cat "$P/padmodes/a.scores" ;;
    esac; }

bof_new() {
    H=$W/home; D=$H/extracted/decrypt; VF=$H/.local/share/godot/app_userdata/GDCraze; ST=$VF.pad
    mkdir -p "$D/padselect" "$H/craze" "$VF"
    for f in GDCraze.x86_64 pad_image1.bin pad_image2.bin; do echo "$f" > "$D/$f"; done
    cp "$W/sel" "$D/padselect/bofselect"
    printf '[standard]\n\nballs=0\n\n[network]\n\npw="x"\n\n[audio]\n\nvol=0\n' > "$VF/user_settings.cfg"
    CONF=$D/padselect/images.conf
    IMG1='image=GDCraze.x86_64|A'; IMG2='image=pad_image1.bin|B'; IMG3='image=pad_image2.bin|C'
}
bof_boot() {
    off
    FAKE_IDX=$1 PADSELECT_HOME=$H PADSELECT_NO_SUDO=1 PADSELECT_CHOICE=$W/choice bash "$CS/padselect_bof.sh" > /dev/null 2>&1
    is "$?" 0 "exit"
    cp "$D/padselect/padselect.log" "$W/out"
}
bof_set() { case "$1" in
    score) echo "$2" > "$VF/user_data.cfg"; echo "$2" > "$VF/user_data_backup.cfg"; echo "$2" > "$VF/pad_scores_a.txt" ;;
    diff) sed -i "s/^balls=.*/balls=$2/" "$VF/user_settings.cfg" ;;
    vol) sed -i "s/^vol=.*/vol=$2/;s/^pw=.*/pw=\"$2\"/" "$VF/user_settings.cfg"; echo "$2" > "$VF/credit_data.cfg" ;;
    mode) echo "$2" > "$VF/pad_coop.scores" ;;
    esac; }
bof_get() { case "$1" in
    score) cat "$VF/user_data.cfg" "$VF/user_data_backup.cfg" "$VF/pad_scores_a.txt" | sort -u | tr '\n' ' ' ;;
    diff) sed -n 's/^balls=//p' "$VF/user_settings.cfg" ;;
    vol) { sed -n 's/^vol=//p;s/^pw="\(.*\)"/\1/p' "$VF/user_settings.cfg"; cat "$VF/credit_data.cfg"; } | sort -u | tr '\n' ' ' ;;
    mode) cat "$VF/pad_coop.scores" ;;
    esac; }

new() {   # new CASE [conf line...]: a machine that has been played on the shared folder
    [ -n "$W" ] && rm -rf "$W"
    CASE=$1; shift
    W=$(mktemp -d); fakes; ${MK}_new; VFG=$VF
    conf "$@"
    put score stock; put diff 3; put vol 10; put mode stock
}
conf() { { echo "$IMG1"; echo "$IMG2"; echo "$IMG3"; for l in "$@"; do echo "$l"; done; echo default=0; echo timeout=5; } > "$CONF"; }
boot() { ${MK}_boot "$1"; }
put() { ${MK}_set "$1" "$2"; }
want() { is "$(${MK}_get "$1" 2>&1 | sed 's/ *$//')" "$2" "$1"; }

suite() {
    new shared
    boot 1; want score stock; put score new; boot 0; want score new
    [ -e "$ST" ] && bad "a conf with no stores made some" || ok

    new two_stores 'scores=1|modes'
    boot 0; want score stock; put score s1; put diff 5
    boot 1; want score s1; want diff 5; has "store modes made"     # a copy to begin with
    put score m1; put diff 1; put vol 20; put mode m1
    boot 0; want score s1; want diff 5; want vol 20; want mode stock
    put vol 30; put score s2
    boot 1; want score m1; want diff 1; want vol 30; want mode m1
    boot 1; want score m1; want vol 30
    boot 2; want score s2; want diff 5; want vol 30               # shares with image 0
    if [ $MK = bof ]; then
        is "$(grep -c '^\[' "$VF/user_settings.cfg")" 3 "sections"
        grep -q 'pw\|"30"' "$W/out" && bad "a value in the log" || ok
    fi

    new shared_table 'scores=1|b' 'hiscores=0|shared' 'hiscores=1|shared' 'hiscores=2|c'
    boot 1; put score s1; put diff 1                                # settings its own, the table shared
    boot 0; want score s1; want diff 3
    boot 2; put score c1; want diff 3                               # the table its own, settings shared
    boot 0; want score s1; put score s2
    boot 1; want score s2; want diff 1
    boot 2; want score c1

    new split_taken_off 'scores=1|b' 'hiscores=0|shared' 'hiscores=1|b' 'hiscores=2|c'
    boot 2; put score c1; put vol 40
    boot 1; put vol 50; put score b1
    conf
    boot 0; want score stock; want vol 50; has "shares one table again"
    [ -e "$ST/state/last" ] && bad "last kept" || ok
    put score s5; boot 1; want score s5

    # played for a while without the menu (another install): the newer scores stay
    new played_without 'scores=1|b'
    boot 0; boot 1; put score b1; off; VFG=$VF; put score alone
    boot 0; want score alone; boot 1; want score b1

    # the store cannot be put in place: the shared folder plays, and its scores stay its own
    new no_bind 'scores=1|b'
    boot 1; put score b1
    FAKE_NOBIND=$VF; export FAKE_NOBIND
    boot 1; want score stock; has "could not be put in place"; put score s1
    unset FAKE_NOBIND
    boot 1; want score b1; boot 0; want score s1

    # the power goes in the middle of loading a table over another one, one folder
    new power_cut 'hiscores=0|shared' 'hiscores=1|b'
    boot 1; put score b1; boot 0; want score stock; put score s1
    boot 1; want score b1; off; VFG=$VF
    printf '%s\n' '=loading' > "$ST/state/held."; put score HALF
    boot 0; want score s1; boot 1; want score b1

    # the power goes while a table is saved
    new power_cut_save 'scores=1|b'
    boot 1; put score b1; boot 0; boot 1; put score b2; off
    echo "=saving" > "$ST/state/from.b"; rm -rf "$ST/scores/b"; mkdir "$ST/scores/b.new"
    boot 0; want score stock; boot 1; want score b2

    # nothing can be written beside the shared folder: it plays as it always did
    new no_room 'scores=1|b'
    : > "$ST"
    boot 1; want score stock; has "this boot uses the shared"

    new bad_name 'scores=1|../x'
    boot 1; want score stock; [ -e "$ST" ] && [ -n "$(ls "$ST/stores" 2>/dev/null)" ] && bad "a store of a bad name" || ok

    # run twice in one boot (the service started again): not bound twice
    new twice 'scores=1|b'
    boot 1; put score b1
    off() { :; }
    [ $MK = jjp ] && rm -f "$W/none"
    "$W/umount" "$W/gen1/Game" 2>/dev/null
    boot 1; want score b1; is "$(grep -c "$VF y" "$W/mounts")" 1 "binds"
    eval "$OFF"
    rm -rf "$W"; W=
}
OFF=$(declare -f off)
# the three launcher and shell pairs at the same time, each with folders of its own
R=$(mktemp -d)
one() { OKS=0 FAILS=0 W=; suite > "$R/$MK.${SH%% *}" 2>&1; echo "$MK under $SH: $OKS ok, $FAILS failed" >> "$R/$MK.${SH%% *}"; [ "$FAILS" = 0 ]; }
pids=()
MK=bof SH=bash; one & pids+=($!)
for SH in dash "busybox sh"; do
    command -v "${SH%% *}" >/dev/null && { MK=jjp; one & pids+=($!); }
done
for p in "${pids[@]}"; do wait "$p" || FAILS=$((FAILS + 1)); done
cat "$R"/*; rm -rf "$R"
[ "$FAILS" = 0 ] && echo "padselect_stores_test: OK"
