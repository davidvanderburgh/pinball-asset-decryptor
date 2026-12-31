#!/bin/bash
# QEMU=qemu-arm-static headless.sh ROOT BIN T DEJAVU - render the menu without
# EGL under qemu-arm-static against the card rootfs libs, check the choice/last
# files, the PPM shape, the default/last-choice precedence, the -invert
# rotation, the art panels (stills, a pinned GIF frame, a missing picture),
# the 5- and 9-image carousels, that every clip ticks on or off screen, the
# past-32 tick at a raised cap when $CAPBIN is set, the --snapshot frame
# (the preview: one frame,
# nothing else started or written), the --frames K run (a whole animation out
# of ONE load), and convert every frame to PNG in $T for eyes.
# The emulator comes from the ENVIRONMENT, not argv: the rig's teardown does
# pkill -f 'arm-binfmt|qemu-arm', and this script's own command line must
# not match it (see the Makefile).
set -e
QEMU=${QEMU:-qemu-arm-static}
ROOT=$1; BIN=$2; T=$3; DEJAVU=$4
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$T"
if [ -f "$DEJAVU" ]; then FONT=$DEJAVU; else FONT=$ROOT/usr/local/spike/VeraMono.ttf; fi

cat > "$T/two.conf" <<'EOF'
# two images, the TMNT pair
image=p3|STERN STOCK|TMNT Pro 1.59.0 - original Stern code
image=p7|TMNT 1987|1.59.0 - upscaled cartoon retheme
default=0
timeout=10
EOF
cat > "$T/three.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|Godzilla Premium 1.15.0 - original Stern code
image=/dev/mmcblk0p7|GODZILLA HEISEI|1.15.0 - the doomwalrus666 retheme, 488 videos, battle callouts
image=/dev/mmcblk0p8|HEISEI ORCHESTRA|1.15.0 - Heisei retheme with the orchestral score
default=1
timeout=0
EOF
cat > "$T/four.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|original code
image=/dev/mmcblk0p7|BUILD ONE|first custom build with a rather long subtitle that has to wrap onto several lines
image=/dev/mmcblk0p8|BUILD TWO|second custom build
image=/dev/mmcblk0p9|A VERY LONG TITLE INDEED|fourth
default=3
timeout=30
EOF

run() {   # run PPM CONF [extra args...]
    runbin "$BIN" "$@"
}
runbin() {   # runbin BINARY PPM CONF [extra args...]
    local bin=$1 ppm=$2 conf=$3; shift 3
    "$QEMU" -L "$ROOT" "$bin" --headless "$ppm" --conf "$conf" --input none --timeout 1 \
        --out "$T/choice" --last "$T/last" --log "$T/headless.log" --font "$FONT" --audio none "$@"
}
expect() {   # expect FILE VALUE
    local got; got=$(cat "$1")
    [ "$got" = "$2" ] || { echo "headless: FAIL $1 holds '$got', expected '$2'"; exit 1; }
}
pix() {   # pix PPM X Y RRGGBB
    python3 "$HERE/mkmedia.py" pix "$1" "$2" "$3" "$4"
}

# 1. plain: default 0, no last file -> choice 0, last 0
rm -f "$T/choice" "$T/last"
run "$T/menu.ppm" "$T/two.conf" --no-invert
expect "$T/choice" 0
expect "$T/last" 0
# header "P6\n1360 768\n255\n" = 16 bytes, then 1360*768*3 bytes of RGB
[ "$(head -c 16 "$T/menu.ppm" | tr '\n' ' ')" = "P6 1360 768 255 " ] || { echo "headless: FAIL PPM header"; exit 1; }
size=$(stat -c %s "$T/menu.ppm")
[ "$size" -eq $((16 + 1360 * 768 * 3)) ] || { echo "headless: FAIL PPM size $size"; exit 1; }
[ -f "$T/menu.ppm.loading.ppm" ] || { echo "headless: FAIL no loading frame"; exit 1; }

# 2. --default 1 with no last file -> choice 1
rm -f "$T/choice" "$T/last"
run "$T/menu_default1.ppm" "$T/two.conf" --default 1 --no-invert
expect "$T/choice" 1
expect "$T/last" 1

# 3. the last-choice file (now 1) beats --default 0
rm -f "$T/choice"
run "$T/menu_last.ppm" "$T/two.conf" --default 0 --no-invert
expect "$T/choice" 1

# 4. --invert: the same frame as (1) rotated 180 degrees
rm -f "$T/choice" "$T/last"
run "$T/menu_invert.ppm" "$T/two.conf" --invert
expect "$T/choice" 0

# 5. three and four images (layout only)
rm -f "$T/choice" "$T/last"
run "$T/menu_three.ppm" "$T/three.conf" --no-invert
expect "$T/choice" 1
rm -f "$T/choice" "$T/last"
run "$T/menu_four.ppm" "$T/four.conf" --no-invert
expect "$T/choice" 3

# 6. a bad conf -> exit 2, no choice
rm -f "$T/choice"
echo "# nothing" > "$T/empty.conf"
if run "$T/x.ppm" "$T/empty.conf"; then echo "headless: FAIL empty conf accepted"; exit 1; fi
[ ! -f "$T/choice" ] || { echo "headless: FAIL choice written for an empty conf"; exit 1; }

# 7. media: two stills and a 4-frame GIF pinned to frame 2, sounds mixed into
#    a dump (no sink). Two cards: x = 60 / 698, pad 28 -> panels at (88,178)
#    and (726,178), 546x168 -> centres (361,262) and (999,262).
python3 "$HERE/mkmedia.py" make "$T/media"
cat > "$T/media.conf" <<'EOF'
image=p3|STERN STOCK|TMNT Pro 1.59.0 - original Stern code|art0.png||music0.wav
image=p7|TMNT 1987|1.59.0 - upscaled cartoon retheme|art1.png|anim1.gif|
sound_move=move.wav
sound_confirm=confirm.wav
volume=40
default=1
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/media.log"
run "$T/menu_media.ppm" "$T/media.conf" --no-invert --media "$T/media" --anim-frame 2 \
    --audio-dump "$T/media_mix.raw" --log "$T/media.log"
expect "$T/choice" 1
pix "$T/menu_media.ppm" 361 262 C03040
pix "$T/menu_media.ppm" 999 262 0000FF
grep -q "media: 2 art, 1 anim (4 frames), 1 music, 0 card confirm, move=y confirm=y" "$T/media.log" || {
    echo "headless: FAIL media log line"; grep media "$T/media.log"; exit 1; }
grep -q "confirm: " "$T/media.log" || { echo "headless: FAIL no confirm wait logged"; exit 1; }
[ "$(stat -c %s "$T/media_mix.raw")" -gt $((44100 * 4)) ] || { echo "headless: FAIL the mix dump is too short"; exit 1; }
python3 - "$T/media_mix.raw" <<'EOF' || exit 1
import sys
d = open(sys.argv[1], "rb").read()
if not any(d):
    raise SystemExit("headless: FAIL the mix dump is all zeros (no music/confirm mixed)")
EOF

# 8. --invert with media: the panel centres land at the mirrored coordinates
rm -f "$T/choice" "$T/last"
run "$T/menu_media_invert.ppm" "$T/media.conf" --invert --media "$T/media" --anim-frame 2
pix "$T/menu_media_invert.ppm" $((1359 - 361)) $((767 - 262)) C03040
pix "$T/menu_media_invert.ppm" $((1359 - 999)) $((767 - 262)) 0000FF

# 9. a missing picture and a bad WAV are non-fatal: the menu still renders
#    and the choice is still written
cat > "$T/missing.conf" <<'EOF'
image=p3|STERN STOCK|TMNT Pro 1.59.0 - original Stern code|art0.png||
image=p7|TMNT 1987|1.59.0 - upscaled cartoon retheme|nope.png|anim1.gif|
image=p7:img2|A VERY LONG TITLE THAT WRAPS|a long subtitle that has to wrap onto several lines to be readable at all|art1.png||
sound_move=bad.wav
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/missing.log"
run "$T/menu_missing.ppm" "$T/missing.conf" --no-invert --media "$T/media" --anim-frame 1 \
    --audio-dump "$T/missing_mix.raw" --log "$T/missing.log"
expect "$T/choice" 0
grep -q "art: cannot load nope.png" "$T/missing.log" || { echo "headless: FAIL missing PNG not logged"; exit 1; }
grep -q "bad.wav: unsupported" "$T/missing.log" || { echo "headless: FAIL bad WAV not refused"; exit 1; }
grep -q "media: 2 art, 1 anim (4 frames), 0 music, 0 card confirm, move=n confirm=n" "$T/missing.log" || {
    echo "headless: FAIL media line with a missing picture"; grep media "$T/missing.log"; exit 1; }
# three cards: x = 60 / 449 / 838, cw 389, pad 28 -> panel centres at x+28+333/2
pix "$T/menu_missing.ppm" $((449 + 28 + 166)) 262 00C000     # frame 1 of the GIF (no still to show)

# 10. carousels: 5 and 9 images, the highlight centred, wrap-around neighbours
{ for i in 1 2 3 4 5; do echo "image=/dev/mmcblk0p7:img$i|BUILD $i|custom build number $i with a subtitle"; done
  echo default=2; echo timeout=0; } > "$T/five.conf"
{ echo "image=/dev/mmcblk0p3|STERN STOCK|Godzilla Premium 1.15.0 - original Stern code|art0.png||"
  for i in 1 2 3 4 5 6 7 8; do
      if [ $((i % 2)) = 0 ]; then a=art1.png; else a="art0.png|anim1.gif"; fi
      echo "image=/dev/mmcblk0p7:img$i|HEISEI BUILD $i|1.15.0 - the doomwalrus666 retheme, variant $i|$a"
  done
  echo default=4; echo timeout=30; } > "$T/nine.conf"
rm -f "$T/choice" "$T/last"
run "$T/menu_five.ppm" "$T/five.conf" --no-invert
expect "$T/choice" 2
rm -f "$T/choice" "$T/last"
run "$T/menu_nine.ppm" "$T/nine.conf" --no-invert --media "$T/media" --anim-frame 1
expect "$T/choice" 4
# the highlighted card is the middle one of three (x = 449): its still is art1
pix "$T/menu_nine.ppm" $((449 + 28 + 166)) 262 2060C0
# its left neighbour (image 3: art0 + anim, not highlighted, pinned -> frame 1)
pix "$T/menu_nine.ppm" $((60 + 28 + 166)) 262 00C000
# a 17th image is refused - as a 17th CARD since item 106, which is the cap
# that bounds the menu; 17 image lines are well inside the image cap of 64
{ for i in $(seq 1 17); do echo "image=p7:img$i|B$i|x"; done; } > "$T/many.conf"
rm -f "$T/choice"
if run "$T/x.ppm" "$T/many.conf"; then echo "headless: FAIL 17 images accepted"; exit 1; fi

# 10a. EVERY clip ticks, on-screen or not.  The carousel shows three cards, but
#      media_tick walks all n images, so image 8 of nine plays while it is off
#      screen.  `played N` in the exit stats is the instrument the past-32 case
#      below is measured with, so it is validated HERE first, at the shipped
#      cap, on an image whose panel is visible (8 is the highlight) and on one
#      whose panel never is (0).
{ for i in 0 1 2 3 4 5 6 7 8; do
      echo "image=/dev/mmcblk0p7:img$i|BUILD $i|custom build number $i|art0.png|anim1.gif|"
  done
  echo default=8; echo timeout=0; } > "$T/nineanim.conf"
rm -f "$T/choice" "$T/last" "$T/tick.log"
run "$T/menu_nineanim.ppm" "$T/nineanim.conf" --no-invert --media "$T/media" --log "$T/tick.log"
expect "$T/choice" 8
for i in 0 8; do
    grep -qE "anim: image $i: played [1-9][0-9]* drawn [1-9][0-9]*," "$T/tick.log" || {
        echo "headless: FAIL image $i's clip did not both advance AND repaint in a 1 s run"; grep "anim: image" "$T/tick.log"; exit 1; }
done

# 10b. PAST 32 (item 105).  The tick used to mark the images that moved in an
#      `unsigned` bitmask (`1u << i`) - undefined from image 32 up, and silent
#      about it.  $CAPBIN is the same sources built at CONF_MAX_IMAGES=$CAP_N
#      (the Makefile's `capbin`), which is the only way to reach that width
#      while a card's cap is 16.  Images 32 and 39 must play exactly as 0 does.
if [ -n "$CAPBIN" ] && [ -f "$CAPBIN" ]; then
    n=${CAP_N:-40}
    { for i in $(seq 0 $((n - 1))); do
          echo "image=/dev/mmcblk0p7:img$i|BUILD $i|custom build number $i|art0.png|anim1.gif|"
      done
      echo default=33; echo timeout=0; } > "$T/cap.conf"
    rm -f "$T/choice" "$T/last" "$T/cap40.log"
    runbin "$CAPBIN" "$T/menu_cap.ppm" "$T/cap.conf" --no-invert --media "$T/media" --log "$T/cap40.log"
    expect "$T/choice" 33
    for i in 0 31 32 33 39; do
        grep -qE "anim: image $i: played [1-9][0-9]* drawn [1-9][0-9]*," "$T/cap40.log" || {
            echo "headless: FAIL image $i ticked without repainting in a $n-image menu (the past-32 mask is back)"
            grep "anim: image" "$T/cap40.log"; exit 1; }
    done
    # and the shipped binary still refuses that conf: the cap is a build-time
    # decision, not something a card can talk the menu into.  40 ungrouped
    # images are 40 CARDS, which is what $CAPBIN raises and the shipped
    # binary holds at 16
    rm -f "$T/choice"
    if run "$T/x.ppm" "$T/cap.conf"; then echo "headless: FAIL a $n-image conf was accepted at cap 16"; exit 1; fi
    python3 "$HERE/ppm2png.py" "$T/menu_cap.ppm" "$T/codeselect_menu_cap.png"

    # 10c. THE FRAME CACHE FOLLOWS THE HIGHLIGHT (item 109).  The budget only
    #      stretches to a handful of clips, and it used to be spent on images
    #      0..k whatever the highlight was - so on a big card the cards being
    #      LOOKED AT could be the ones decoding a frame at a time, at 13 ms a
    #      frame on the machine.  PAD_ANIM_CACHE_MB forces the budget small
    #      enough that a synthetic clip set can reach it; the cached list must
    #      then sit on the highlight and image 0 must NOT be in it.
    rm -f "$T/choice" "$T/last" "$T/aim.log"
    PAD_ANIM_CACHE_MB=2 runbin "$CAPBIN" "$T/menu_aim.ppm" "$T/cap.conf" --no-invert \
        --media "$T/media" --default 33 --log "$T/aim.log"
    aim=$(grep -oE "anim: cache on image 33: .*" "$T/aim.log" | head -1)
    [ -n "$aim" ] || { echo "headless: FAIL no cache line for highlight 33"; grep "anim: cache" "$T/aim.log"; exit 1; }
    set=$(echo "$aim" | sed -n 's/.*\[\([0-9 ]*\)\].*/\1/p')
    [ -n "$set" ] || { echo "headless: FAIL the cache line does not name its clips: $aim"; exit 1; }
    case " $set " in
        *" 33 "*) ;;
        *) echo "headless: FAIL the highlighted card is not cached: [$set]"; exit 1;;
    esac
    case " $set " in
        *" 0 "*) echo "headless: FAIL image 0 is cached at highlight 33 - the budget still goes in image order: [$set]"; exit 1;;
    esac
    # nearest first: the highlight, then its two neighbours, before anything further out
    [ "${set%% *}" = 33 ] || { echo "headless: FAIL the highlight is not first in the cached set: [$set]"; exit 1; }
    echo "headless: cache aimed on 33 -> [$set]"
    # and the budget really did bind, or the test proved nothing
    grep -q "on demand, over the 2 MB budget" "$T/aim.log" || {
        echo "headless: FAIL the 2 MB budget did not bind, so eviction was never exercised"
        grep "anim: cache" "$T/aim.log"; exit 1; }
else
    echo "headless: SKIP the past-32 and cache-aim cases (no CAPBIN; make check builds it)"
fi

# 11. --snapshot: ONE frame, what the machine shows the moment the menu
#     appears, nothing started or written but the PPM. --highlight 1
#     --anim-frame 2 on the media conf: card 1's GIF at frame 2 (blue) and
#     card 0's still at the panel centres; the countdown line (amber, 38 px on
#     baseline 718) holds the conf's timeout as if just started; the stdout
#     line names the frame count; no choice/last/LOADING file; no input or
#     audio opened (no nb/spi/audio line in the log, and the WAVs are not even
#     loaded: 0 music, move=n). The snap helper passes neither --input nor
#     --audio: their defaults (hw, auto) must not matter.
snap() {   # snap PPM CONF [extra args...] -> stdout in $T/snap.out
    local ppm=$1 conf=$2; shift 2
    "$QEMU" -L "$ROOT" "$BIN" --snapshot "$ppm" --conf "$conf" --out "$T/choice" --last "$T/last" \
        --log "$T/snap.log" --font "$FONT" "$@" > "$T/snap.out"
}
band() {   # band PPM X0 Y0 X1 Y1 RRGGBB - at least one pixel of that colour in the rectangle
    python3 "$HERE/mkmedia.py" band "$@"
}
rm -f "$T/choice" "$T/last" "$T/snap.log"
snap "$T/snap_1_2.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --anim-frame 2 || {
    echo "headless: FAIL snapshot exit $?"; cat "$T/snap.out"; exit 1; }
[ "$(head -c 16 "$T/snap_1_2.ppm" | tr '\n' ' ')" = "P6 1360 768 255 " ] || { echo "headless: FAIL snapshot PPM header"; exit 1; }
[ "$(stat -c %s "$T/snap_1_2.ppm")" -eq $((16 + 1360 * 768 * 3)) ] || { echo "headless: FAIL snapshot PPM size"; exit 1; }
[ ! -f "$T/choice" ] && [ ! -f "$T/last" ] || { echo "headless: FAIL the snapshot wrote a choice/last file"; exit 1; }
[ ! -f "$T/snap_1_2.ppm.loading.ppm" ] || { echo "headless: FAIL the snapshot wrote a LOADING frame"; exit 1; }
pix "$T/snap_1_2.ppm" 361 262 C03040                 # card 0: its still
pix "$T/snap_1_2.ppm" 999 262 0000FF                 # card 1 (highlighted): GIF frame 2
band "$T/snap_1_2.ppm" 300 684 1060 722 FFC42D       # 'starting TMNT 1987 in 1 s'
grep -qF "snapshot: $T/snap_1_2.ppm 1360x768, highlight 1 (TMNT 1987) from --highlight, frame 2 of 4, timeout 1 s, invert 0, font $FONT, media $T/media" "$T/snap.out" || {
    echo "headless: FAIL snapshot stdout line"; cat "$T/snap.out"; exit 1; }
grep -qF ", pictures 1:899,255,200,112" "$T/snap.out" || {
    echo "headless: FAIL snapshot pictures field (highlighted)"; cat "$T/snap.out"; exit 1; }
grep -q "media: 2 art, 1 anim (4 frames), 0 music, 0 card confirm, move=n confirm=n" "$T/snap.log" || {
    echo "headless: FAIL the snapshot touched the sounds"; grep media "$T/snap.log"; exit 1; }
if grep -qE "(nb|spi|audio): " "$T/snap.log"; then echo "headless: FAIL the snapshot opened input or audio"; exit 1; fi
# card 1 NOT highlighted plays its animation too (David, 2026-09-03: every
# card plays, all the time), so --anim-frame 2 pins IT at frame 2 as well;
# card 0 has no animation -> its still, and 'frame 0 of 0' for the
# highlighted card's own count.  The 'pictures' field names every visible
# animated card's rectangle, highlighted or not.
snap "$T/snap_0_2.ppm" "$T/media.conf" --media "$T/media" --highlight 0 --anim-frame 2
pix "$T/snap_0_2.ppm" 361 262 C03040
pix "$T/snap_0_2.ppm" 999 262 0000FF
grep -qF "highlight 0 (STERN STOCK) from --highlight, frame 0 of 0," "$T/snap.out" || {
    echo "headless: FAIL snapshot frame count without an animation"; cat "$T/snap.out"; exit 1; }
grep -qF ", pictures 1:899,255,200,112" "$T/snap.out" || {
    echo "headless: FAIL snapshot pictures field"; cat "$T/snap.out"; exit 1; }
# 11a. A PICTURE THAT FILLS ITS TILE (PAD-2788) is one whose file is named -full: the
#      picture reaches the tile's edges, the name is drawn over it, 'pictures' is the
#      whole tile, and --over-out is the menu with a hole where the clip plays.
cp "$T/media/art0.png" "$T/media/art0-full.png"; cp "$T/media/anim1.gif" "$T/media/anim1-full.gif"
sed -e 's/art0\.png/art0-full.png/; s/anim1\.gif/anim1-full.gif/' "$T/media.conf" > "$T/full.conf"
snap "$T/snap_full.ppm" "$T/full.conf" --media "$T/media" --highlight 1 --anim-frame 2 --over-out "$T/over.pam"
pix "$T/snap_full.ppm" 361 262 C03040                # card 0: its still, where the panel was...
pix "$T/snap_full.ppm" 76 262 C03040                 # ...and out to the tile's left edge
pix "$T/snap_full.ppm" 1284 262 0000FF               # card 1's clip, out to its right edge
band "$T/snap_full.ppm" 698 380 1300 480 FFFFFF      # its name, over the clip
grep -qE ", pictures 1:698,[0-9]+,602,460" "$T/snap.out" || {
    echo "headless: FAIL snapshot pictures field of a filled tile"; cat "$T/snap.out"; exit 1; }
python3 "$HERE/mkmedia.py" over "$T/over.pam" || { echo "headless: FAIL --over-out"; exit 1; }
# 11b. A PICTURE BEHIND THE WHOLE MENU (PAD-2788): it reaches the corners, the tiles lie
#      over it, and a file that cannot be opened leaves the frame exactly as without one.
cp "$T/media/art0.png" "$T/media/backdrop.png"; echo nothing > "$T/media/broken.png"
for b in backdrop broken gone; do
    { cat "$T/media.conf"; echo "backdrop=$b.png"; } > "$T/back_$b.conf"
    snap "$T/snap_back_$b.ppm" "$T/back_$b.conf" --media "$T/media" --highlight 0 --anim-frame 2
done
for xy in "0 0" "1359 0" "0 767" "1359 767" "680 400"; do pix "$T/snap_back_backdrop.ppm" $xy C03040; done
pix "$T/snap_back_backdrop.ppm" 999 262 0000FF       # card 1's clip, over it
cmp "$T/snap_0_2.ppm" "$T/snap_back_broken.ppm" && cmp "$T/snap_0_2.ppm" "$T/snap_back_gone.ppm" || {
    echo "headless: FAIL a background that cannot be opened changed the frame"; exit 1; }

# 11c. ONE SONG UNDER THE WHOLE MENU (PAD-2788): a card without music plays it, from its first
#      sample and unbroken; a file this long (over 4 MB) is mapped, not loaded.
python3 - "$T/media/soundtrack.wav" <<'EOF'
import array, sys, wave
w = wave.open(sys.argv[1], "wb"); w.setparams((2, 2, 44100, 0, "NONE", ""))
w.writeframes(array.array("h", [v for i in range(44100 * 30) for v in (4000 + i % 20000,) * 2]).tobytes()); w.close()
EOF
{ grep -v "^sound_\|^volume" "$T/media.conf"; echo "volume=100"; echo "soundtrack=soundtrack.wav"; } > "$T/song.conf"
rm -f "$T/choice" "$T/last" "$T/song.log"
run "$T/song.ppm" "$T/song.conf" --no-invert --media "$T/media" --anim-frame 2 \
    --audio-dump "$T/song.raw" --log "$T/song.log"
grep -q "soundtrack: soundtrack.wav under every card" "$T/song.log" || { echo "headless: FAIL no soundtrack line"; exit 1; }
python3 - "$T/song.raw" <<'EOF' || exit 1
import array, sys
d = array.array("h"); d.frombytes(open(sys.argv[1], "rb").read()); d = d[::2]
at = next((i for i, v in enumerate(d) if v), None)
if at is None:
    raise SystemExit("headless: FAIL the soundtrack is silent")
gain, n = d[at] / 4000.0, 30000
if any(abs(d[at + i] - gain * (4000 + i % 20000)) > 12 for i in range(0, n, 7)):
    raise SystemExit("headless: FAIL the soundtrack is not the song from its start")
EOF
# a frame past the end wraps (6 of 4 -> 2)
snap "$T/snap_wrap.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --anim-frame 6
pix "$T/snap_wrap.ppm" 999 262 0000FF
grep -qF "frame 2 of 4," "$T/snap.out" || { echo "headless: FAIL snapshot frame wrap"; cat "$T/snap.out"; exit 1; }
# no --highlight: the conf default (1) - never the last-choice file, which is
# neither read nor written
echo 0 > "$T/last"
snap "$T/snap_def.ppm" "$T/media.conf" --media "$T/media"
grep -qF "highlight 1 (TMNT 1987) from conf default, frame 0 of 4," "$T/snap.out" || {
    echo "headless: FAIL snapshot default highlight"; cat "$T/snap.out"; exit 1; }
pix "$T/snap_def.ppm" 999 262 FF0000                 # frame 0
expect "$T/last" 0
rm -f "$T/last"
# timeout 0: 'press START to boot ...' in the same amber on the same baseline
snap "$T/snap_wait.ppm" "$T/three.conf"
band "$T/snap_wait.ppm" 300 684 1060 722 FFC42D
grep -qF "highlight 1 (GODZILLA HEISEI) from conf default, frame 0 of 0, timeout 0 s," "$T/snap.out" || {
    echo "headless: FAIL snapshot timeout-0 line"; cat "$T/snap.out"; exit 1; }
# a missing media directory: every picture fails, the cards render without
# them, exit 0
rm -f "$T/snap.log"
snap "$T/snap_nomedia.ppm" "$T/missing.conf" --media "$T/nonexistent" --highlight 2
grep -q "art: cannot load art0.png" "$T/snap.log" || { echo "headless: FAIL missing media dir not logged"; exit 1; }
grep -q "anim: cannot open anim1.gif" "$T/snap.log" || { echo "headless: FAIL missing GIF not logged"; exit 1; }
grep -q "media: 0 art, 0 anim (0 frames), 0 music, 0 card confirm, move=n confirm=n" "$T/snap.log" || {
    echo "headless: FAIL media line without a media dir"; grep media "$T/snap.log"; exit 1; }
band "$T/snap_nomedia.ppm" 300 684 1060 722 FFC42D
# THEMES (theme.h): theme= picks a built-in, color_<role>= puts one colour on
# top of it, theme=custom is the default plus the overrides, an unknown name
# falls back to the default and says so, a bad colour value is ignored - and
# none of it can keep a machine from booting
cat > "$T/theme.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|original code
image=/dev/mmcblk0p7|TMNT 1987|retheme
default=1
timeout=0
theme=daylight
EOF
rm -f "$T/snap.log"
snap "$T/snap_theme.ppm" "$T/theme.conf"
pix "$T/snap_theme.ppm" 5 5 F2F0EA                   # daylight's background...
band "$T/snap_theme.ppm" 300 684 1060 722 C2410C     # ...and its countdown line
grep -q "theme: daylight (0 of 14 colours set by the conf)" "$T/snap.log" || {
    echo "headless: FAIL theme log"; cat "$T/snap.log"; exit 1; }
cat > "$T/custom.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|original code
image=/dev/mmcblk0p7|TMNT 1987|retheme
default=1
timeout=0
theme=custom
color_background=#102030
color_countdown=00FF00
color_frame_hl=notacolour
color_nosuchrole=ffffff
EOF
rm -f "$T/snap.log"
snap "$T/snap_custom.ppm" "$T/custom.conf"
pix "$T/snap_custom.ppm" 5 5 102030
band "$T/snap_custom.ppm" 300 684 1060 722 00FF00
grep -q "theme: custom (2 of 14 colours set by the conf, 2 colour values ignored)" "$T/snap.log" || {
    echo "headless: FAIL custom theme log"; cat "$T/snap.log"; exit 1; }
sed 's/^theme=custom$/theme=nosuchtheme/' "$T/custom.conf" > "$T/unknown.conf"
rm -f "$T/snap.log"
snap "$T/snap_unknown.ppm" "$T/unknown.conf"
pix "$T/snap_unknown.ppm" 5 5 102030                 # the overrides still apply on the fallback
grep -q "theme: 'nosuchtheme' is not a theme, using midnight" "$T/snap.log" || {
    echo "headless: FAIL unknown theme log"; cat "$T/snap.log"; exit 1; }
grep -q "theme: midnight (2 of 14 colours set by the conf, 2 colour values ignored)" "$T/snap.log" || {
    echo "headless: FAIL unknown theme falls back"; cat "$T/snap.log"; exit 1; }
# no theme key at all: the default, and the pixels this program always drew
rm -f "$T/snap.log"
snap "$T/snap_notheme.ppm" "$T/three.conf"
pix "$T/snap_notheme.ppm" 5 5 0B0E13
band "$T/snap_notheme.ppm" 300 684 1060 722 FFC42D
grep -q "theme: midnight (0 of 14 colours set by the conf)" "$T/snap.log" || {
    echo "headless: FAIL default theme log"; cat "$T/snap.log"; exit 1; }
# refused, exit 2, no PPM: --highlight past the end, an empty conf,
# --snapshot together with --headless
rm -f "$T/snap_bad.ppm"
if snap "$T/snap_bad.ppm" "$T/media.conf" --media "$T/media" --highlight 2; then echo "headless: FAIL --highlight 2 of 2 accepted"; exit 1; fi
grep -qF "error: --highlight 2 out of range (2 images)" "$T/snap.out" || {
    echo "headless: FAIL no error line for --highlight 2"; cat "$T/snap.out"; exit 1; }
if snap "$T/snap_bad.ppm" "$T/empty.conf"; then echo "headless: FAIL snapshot of an empty conf accepted"; exit 1; fi
grep -qF "error: " "$T/snap.out" || { echo "headless: FAIL no error line for the empty conf"; exit 1; }
if snap "$T/snap_bad.ppm" "$T/media.conf" --headless "$T/x.ppm" 2>/dev/null; then echo "headless: FAIL --snapshot with --headless accepted"; exit 1; fi
[ ! -f "$T/snap_bad.ppm" ] || { echo "headless: FAIL a refused snapshot wrote a PPM"; exit 1; }

# 12. --frames K: a WHOLE RUN of frames out of ONE load, which is the whole
#     point - the preview used to pay a process start and a re-decode of every
#     PNG, GIF and font for each frame it showed. K > 1 turns the --snapshot
#     value into a printf pattern holding the frame number, so the caller keeps
#     its own file names.
# K = 1 is the old path to the byte: the same picture and the same stdout line
# as no --frames at all (the file name is the only difference, so it is masked)
rm -f "$T/f1.ppm" "$T/f1n.ppm"
snap "$T/f1.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --anim-frame 2
sed 's#/f1\.ppm#/FRAME#' "$T/snap.out" > "$T/f1.out"
snap "$T/f1n.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --anim-frame 2 --frames 1
sed 's#/f1n\.ppm#/FRAME#' "$T/snap.out" > "$T/f1n.out"
cmp -s "$T/f1.ppm" "$T/f1n.ppm" || { echo "headless: FAIL --frames 1 is not the single-frame picture"; exit 1; }
cmp -s "$T/f1.out" "$T/f1n.out" || { echo "headless: FAIL --frames 1 changed the stdout line"; diff "$T/f1.out" "$T/f1n.out"; exit 1; }
# a '%' in the name is a NAME with K = 1, never a pattern
rm -f "$T/100%_f1.ppm"
snap "$T/100%_f1.ppm" "$T/media.conf" --media "$T/media" --highlight 1
[ -f "$T/100%_f1.ppm" ] || { echo "headless: FAIL K=1 expanded a '%' in the file name"; exit 1; }

# four frames, one run: the GIF's four colours in turn at the highlighted
# panel centre, card 0's still unmoved in every one, four DIFFERENT files
rm -f "$T"/run_*.ppm
snap "$T/run_%d.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --frames 4
i=0
for want in FF0000 00C000 0000FF FFFF00; do
    [ -f "$T/run_$i.ppm" ] || { echo "headless: FAIL --frames 4 wrote no run_$i.ppm"; exit 1; }
    pix "$T/run_$i.ppm" 999 262 "$want"      # the animation moves
    pix "$T/run_$i.ppm" 361 262 C03040       # and only the animation moves
    grep -qF "snapshot: $T/run_$i.ppm 1360x768, highlight 1 (TMNT 1987) from --highlight, frame $i of 4," "$T/snap.out" || {
        echo "headless: FAIL no snapshot line for frame $i"; cat "$T/snap.out"; exit 1; }
    i=$((i + 1))
done
[ "$(ls "$T"/run_*.ppm | wc -l)" = 4 ] || { echo "headless: FAIL --frames 4 wrote $(ls "$T"/run_*.ppm | wc -l) files"; exit 1; }
for a in 0 1 2 3; do
    for b in 0 1 2 3; do
        if [ "$a" -lt "$b" ] && cmp -s "$T/run_$a.ppm" "$T/run_$b.ppm"; then
            echo "headless: FAIL --frames 4: frames $a and $b are the same picture"; exit 1
        fi
    done
done

# the run wraps at the end of the animation, and each file is named for the
# FRAME it holds, not for its place in the run: 3, 0, 1
rm -f "$T"/wrap_*.ppm
snap "$T/wrap_%d.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --anim-frame 3 --frames 3
pix "$T/wrap_3.ppm" 999 262 FFFF00
pix "$T/wrap_0.ppm" 999 262 FF0000
pix "$T/wrap_1.ppm" 999 262 00C000
[ ! -f "$T/wrap_2.ppm" ] || { echo "headless: FAIL --anim-frame 3 --frames 3 wrote frame 2"; exit 1; }
for f in 3 0 1; do
    grep -qF "snapshot: $T/wrap_$f.ppm 1360x768, highlight 1 (TMNT 1987) from --highlight, frame $f of 4," "$T/snap.out" || {
        echo "headless: FAIL no wrapped snapshot line for frame $f"; cat "$T/snap.out"; exit 1; }
done

# more frames than the animation has would only rewrite files this same run
# has already written: trimmed, and said in the log
rm -f "$T"/cap_*.ppm "$T/cap.log"
snap "$T/cap_%d.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --frames 8 --log "$T/cap.log"
[ "$(ls "$T"/cap_*.ppm | wc -l)" = 4 ] || { echo "headless: FAIL --frames 8 on a 4-frame GIF wrote $(ls "$T"/cap_*.ppm | wc -l) files"; exit 1; }
grep -q "snapshot: 8 frames asked for, image 1 has 4: 4 written" "$T/cap.log" || {
    echo "headless: FAIL no cap line in the log"; grep snapshot "$T/cap.log"; exit 1; }

# a card with NO animation has nothing to step: ONE file, and the log says so
# (its 'frame 0 of 0' already tells a caller to stop asking)
rm -f "$T"/still_*.ppm "$T/still.log"
snap "$T/still_%d.ppm" "$T/media.conf" --media "$T/media" --highlight 0 --frames 4 --log "$T/still.log"
[ "$(ls "$T"/still_*.ppm | wc -l)" = 1 ] || { echo "headless: FAIL a still card wrote $(ls "$T"/still_*.ppm | wc -l) files"; exit 1; }
[ -f "$T/still_0.ppm" ] || { echo "headless: FAIL the one still frame is not still_0.ppm"; exit 1; }
grep -q "snapshot: image 0 has no animation: 1 frame, not 4" "$T/still.log" || {
    echo "headless: FAIL no 'no animation' line in the log"; grep snapshot "$T/still.log"; exit 1; }
grep -qF "frame 0 of 0," "$T/snap.out" || { echo "headless: FAIL still frame count"; cat "$T/snap.out"; exit 1; }

# refused BEFORE a byte is written: K out of range, and every pattern that is
# not exactly one bare %d. The message goes to stderr, like the other argument
# refusals, and nothing is left on disk.
rm -f "$T"/bad_* "$T/bad.ppm"
refuse() {   # refuse WHAT SNAPSHOT-VALUE [extra args...]
    local what=$1 val=$2; shift 2
    if "$QEMU" -L "$ROOT" "$BIN" --snapshot "$val" --conf "$T/media.conf" --media "$T/media" \
        --font "$FONT" "$@" > "$T/snap.out" 2> "$T/snap.err"; then
        echo "headless: FAIL $what accepted"; cat "$T/snap.out"; exit 1
    fi
    grep -q "^codeselect: " "$T/snap.err" || {
        echo "headless: FAIL $what refused without a message"; cat "$T/snap.err"; exit 1; }
}
refuse "--frames 0"                "$T/bad_%d.ppm"    --frames 0
refuse "--frames 151"              "$T/bad_%d.ppm"    --frames 151
refuse "a pattern with no %d"      "$T/bad.ppm"       --frames 4
refuse "a pattern with two %d"     "$T/bad_%d_%d.ppm" --frames 4
refuse "a %s in the pattern"       "$T/bad_%s.ppm"    --frames 4
refuse "a width in the pattern"    "$T/bad_%03d.ppm"  --frames 4
refuse "a pattern ending in %"     "$T/bad_%"         --frames 4
[ -z "$(ls "$T"/bad_* "$T/bad.ppm" 2>/dev/null)" ] || { echo "headless: FAIL a refused --frames run wrote a file"; exit 1; }
# and K > 1 belongs to --snapshot alone
if run "$T/x.ppm" "$T/two.conf" --frames 4 2>/dev/null; then echo "headless: FAIL --frames 4 without --snapshot accepted"; exit 1; fi
# a literal percent survives a pattern
rm -f "$T"/pc_*
snap "$T/pc_100%%_%d.ppm" "$T/media.conf" --media "$T/media" --highlight 1 --frames 2
[ -f "$T/pc_100%_0.ppm" ] && [ -f "$T/pc_100%_1.ppm" ] || { echo "headless: FAIL '%%' in a pattern"; ls "$T"/pc_*; exit 1; }

python3 "$HERE/ppm2png.py" "$T/run_0.ppm" "$T/codeselect_frames_0.png"
python3 "$HERE/ppm2png.py" "$T/run_3.ppm" "$T/codeselect_frames_3.png"
python3 "$HERE/ppm2png.py" "$T/snap_1_2.ppm" "$T/codeselect_snapshot.png"
python3 "$HERE/ppm2png.py" "$T/snap_nomedia.ppm" "$T/codeselect_snapshot_nomedia.png"
python3 "$HERE/ppm2png.py" "$T/menu.ppm" "$T/codeselect_menu.png"
# 13. volume=machine: the MASTER VOLUME SETTING off the card's /data/nv mirror
#     (nvm.h) - the newest generation wins, a missing store falls back to the
#     title's factory level, and --volume still overrides both
python3 "$HERE/mkmedia.py" nvm "$T/nv/NVM" 33
cat > "$T/machine.conf" <<EOF
image=p3|A|a
image=p7|B|b
volume=machine
machine_volume=$T/nv/NVM|73fa9f7f0223dfa965f070fa2d0d49ed0efaec62|18
default=0
timeout=1
EOF
run "$T/menu_machine.ppm" "$T/machine.conf" --log "$T/machine.log"
grep -q "audio: volume follows the machine: 33/63 ($T/nv/NVM/00000002)" "$T/machine.log" \
    || { echo "headless: FAIL volume=machine did not read 33/63 from the newest generation"; grep audio "$T/machine.log"; exit 1; }
rm -rf "$T/nv"
run "$T/menu_machine.ppm" "$T/machine.conf" --log "$T/machine.log"
grep -q "no setting read (no store in $T/nv/NVM); the title's factory 18/63" "$T/machine.log" \
    || { echo "headless: FAIL volume=machine without a store did not fall back to the factory level"; grep audio "$T/machine.log"; exit 1; }
run "$T/menu_machine.ppm" "$T/machine.conf" --log "$T/machine.log" --volume 70
grep -q "audio: --volume 70 overrides volume=machine" "$T/machine.log" \
    || { echo "headless: FAIL --volume did not override volume=machine"; grep audio "$T/machine.log"; exit 1; }
expect "$T/choice" 0

# 13b. edition= (PAD-495): every image an edition of one game, NO MENU - the
#      game's EDITION setting (SHA1 of the caption "EDITION") off the same
#      mirror picks; what cannot be read, or is out of range, boots image 0;
#      a line this cannot read is warned about and the menu comes up as before
EDKEY=8f5d41acb4b51429c82e3d1668953fa2f4f528d3
python3 "$HERE/mkmedia.py" nvm "$T/nved/NVM" 2 "$EDKEY"
cat > "$T/edition.conf" <<EOF
image=p3|STANDARD|Godzilla 1.16
image=p7|70TH ANNIVERSARY|Godzilla 1.16
edition=$T/nved/NVM|$EDKEY|2
default=0
timeout=10
EOF
rm -f "$T/edition.ppm" "$T/choice"
run "$T/edition.ppm" "$T/edition.conf" --log "$T/edition.log"
expect "$T/choice" 1
expect "$T/last" 1
grep -q "edition: the machine's EDITION is 2 of 2 ($T/nved/NVM/00000002)" "$T/edition.log" \
    || { echo "headless: FAIL edition= did not read 2 from the newest generation"; grep edition "$T/edition.log"; exit 1; }
[ ! -e "$T/edition.ppm" ] || { echo "headless: FAIL an editions card drew a menu"; exit 1; }
python3 "$HERE/mkmedia.py" nvm "$T/nved/NVM" 5 "$EDKEY"
run "$T/edition.ppm" "$T/edition.conf" --log "$T/edition.log"
expect "$T/choice" 0
grep -q "edition: the machine's EDITION reads 5, not one of 1-2 on this card" "$T/edition.log" \
    || { echo "headless: FAIL an EDITION past the images did not boot image 0"; grep edition "$T/edition.log"; exit 1; }
rm -rf "$T/nved"
echo 1 > "$T/last"
run "$T/edition.ppm" "$T/edition.conf" --log "$T/edition.log"
expect "$T/choice" 0
grep -q "edition: no EDITION setting read (no store in $T/nved/NVM); edition 1 boots" "$T/edition.log" \
    || { echo "headless: FAIL an editions card with no store did not boot edition 1"; grep edition "$T/edition.log"; exit 1; }
sed "s/|$EDKEY|2/|not-a-key|2/" "$T/edition.conf" > "$T/edition_bad.conf"
run "$T/edition.ppm" "$T/edition_bad.conf" --log "$T/edition.log"
grep -q "edition=.* names no store, no key or no 2..64 editions: the menu is shown" "$T/edition.log" \
    || { echo "headless: FAIL a broken edition= line was not warned about"; grep conf: "$T/edition.log"; exit 1; }
[ -e "$T/edition.ppm" ] || { echo "headless: FAIL a broken edition= line did not bring the menu up"; exit 1; }
# 13c. edition=pad|<key>|<n>|<default> (Simon, 2026-12-03): EDITION kept as one of PAD's shared settings - the pick
#      read from the runtime's settings file ("<key> <value>" lines); no file, or no line yet, boots the card's
#      default; still no menu
cat > "$T/edpad.conf" <<EOF
image=p3|STANDARD|Godzilla 1.16
image=p7|70TH ANNIVERSARY|Godzilla 1.16
edition=pad|edition|2|2
default=0
timeout=10
EOF
export CODESELECT_PAD_STATE="$T/padstate"
printf 'music_mode 1\nedition 1\nhandicap 0\n' > "$T/padstate"
rm -f "$T/edpad.ppm" "$T/choice"
run "$T/edpad.ppm" "$T/edpad.conf" --log "$T/edpad.log"
expect "$T/choice" 0
grep -q "edition: the machine's EDITION is 1 of 2 ($T/padstate)" "$T/edpad.log" \
    || { echo "headless: FAIL edition=pad did not read 1 from PAD's settings file"; grep edition "$T/edpad.log"; exit 1; }
[ ! -e "$T/edpad.ppm" ] || { echo "headless: FAIL an editions card (pad) drew a menu"; exit 1; }
printf 'edition 2\nmusic_mode 1\n' > "$T/padstate"
run "$T/edpad.ppm" "$T/edpad.conf" --log "$T/edpad.log"
expect "$T/choice" 1
printf 'music_mode 1\n' > "$T/padstate"
run "$T/edpad.ppm" "$T/edpad.conf" --log "$T/edpad.log"
expect "$T/choice" 1
grep -q "the card's default, edition 2, boots" "$T/edpad.log" \
    || { echo "headless: FAIL edition=pad with no value did not boot the card's default"; grep edition "$T/edpad.log"; exit 1; }
rm -f "$T/padstate"
sed "s/|2|2$/|2|1/" "$T/edpad.conf" > "$T/edpad1.conf"
run "$T/edpad.ppm" "$T/edpad1.conf" --log "$T/edpad.log"
expect "$T/choice" 0
unset CODESELECT_PAD_STATE
# the preview still draws the cards
snap "$T/edition_snap.ppm" "$T/edition.conf"
[ -e "$T/edition_snap.ppm" ] || { echo "headless: FAIL --snapshot of an editions card drew nothing"; exit 1; }

# THE LOG IS BOUNDED: one run, one file (the previous run's kept as .1), and a
# run writes at most PAD_LOG_CAP bytes (1 MiB without the override) - a card
# cannot fill up with menu logs however many boots it sees
rm -f "$T/rot.log" "$T/rot.log.1"
run "$T/menu_rot.ppm" "$T/two.conf" --log "$T/rot.log" --no-invert
run "$T/menu_rot.ppm" "$T/two.conf" --log "$T/rot.log" --no-invert
[ "$(grep -c 'codeselect .* starting' "$T/rot.log")" = 1 ] || {
    echo "headless: FAIL the log is not one run's file (banners: $(grep -c 'codeselect .* starting' "$T/rot.log"))"; exit 1; }
[ "$(grep -c 'codeselect .* starting' "$T/rot.log.1")" = 1 ] || { echo "headless: FAIL the previous run's log was not kept as .1"; exit 1; }
PAD_LOG_CAP=600 run "$T/menu_rot.ppm" "$T/two.conf" --log "$T/rot.log" --no-invert
grep -q "log: 0 KB this run: the file stops here (stderr goes on)" "$T/rot.log" || {
    echo "headless: FAIL no cap line in a 600-byte-capped log"; tail -3 "$T/rot.log"; exit 1; }
size=$(stat -c %s "$T/rot.log")
[ "$size" -lt 1000 ] || { echo "headless: FAIL the capped log is $size bytes"; exit 1; }
expect "$T/choice" 0

# 15. IMAGE GROUPS (item 106).  Several image lines shown as ONE card, whose
#     confirm boots a member at random.  The properties worth proving are that
#     the CHOICE FILE still holds an image index (select.sh never learns that
#     groups exist), that the roll never repeats the last member, and that
#     every way of writing a group wrong is dropped rather than fatal.
cat > "$T/group.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|the primary|art0.png||
image=/dev/mmcblk0p3:img1|CUSTOM A|first custom build|art1.png||
image=/dev/mmcblk0p3:img2|CUSTOM B|second custom build|art2.png||
group=3-5|JUKEBOX|a different song set every power-up|art0.png|anim1.gif|
image=/dev/mmcblk0p3:img3|JUKEBOX - set 1|Help!, Yesterday
image=/dev/mmcblk0p3:img4|JUKEBOX - set 2|Let It Be, Hey Jude
image=/dev/mmcblk0p3:img5|JUKEBOX - set 3|Come Together, Something
default=4
timeout=1
EOF

# 15a. SIX image lines are FOUR cards, and the group is the fourth.  default=4
#      is a MEMBER, so the highlight lands on its group's card - that mapping
#      is why a remembered member needs no state file of its own.
rm -f "$T/choice" "$T/last" "$T/grp.log"
run "$T/menu_group.ppm" "$T/group.conf" --no-invert --media "$T/media" --log "$T/grp.log"
grep -q "conf: 6 image line(s) in 4 card(s), 1 group(s)" "$T/grp.log" || {
    echo "headless: FAIL six images did not come out as four cards"; grep "^conf:" "$T/grp.log"; exit 1; }
grep -q "highlight 4 (JUKEBOX) from conf default, card 4/4 (group JUKEBOX, 3 members)" "$T/grp.log" || {
    echo "headless: FAIL the menu line does not name the group"; grep "menu:" "$T/grp.log"; exit 1; }
# the countdown boots a MEMBER, and both index files hold that image
chose=$(cat "$T/choice")
case "$chose" in 3|4|5) ;; *) echo "headless: FAIL the group booted image '$chose', not one of 3-5"; exit 1;; esac
expect "$T/last" "$chose"
grep -q "group: card 4 boots image $chose (rolled from JUKEBOX (not-last): 3 candidates" "$T/grp.log" || {
    echo "headless: FAIL no roll line"; grep "group:" "$T/grp.log"; exit 1; }
# `chose N` keeps its prefix - padsw_test.py greps it - and gains the clause
grep -qE "chose $chose JUKEBOX - set [123] \(rolled from JUKEBOX \(not-last\): 3 candidates" "$T/grp.log" || {
    echo "headless: FAIL the chose line lost its shape"; grep "chose " "$T/grp.log"; exit 1; }

# 15b. --pick boots a named member without rolling; a --pick that is not a
#      member of the confirmed card is refused and the roll happens anyway,
#      because a menu must never boot something it did not offer.
rm -f "$T/choice" "$T/last"
run "$T/menu_pick.ppm" "$T/group.conf" --no-invert --media "$T/media" --pick 5
expect "$T/choice" 5
rm -f "$T/choice" "$T/last" "$T/pick.log"
run "$T/menu_pick2.ppm" "$T/group.conf" --no-invert --media "$T/media" --pick 1 --log "$T/pick.log"
grep -q -- "--pick 1 is not a member of JUKEBOX: rolling instead" "$T/pick.log" || {
    echo "headless: FAIL --pick 1 was not refused"; grep "pick" "$T/pick.log"; exit 1; }
chose=$(cat "$T/choice")
case "$chose" in 3|4|5) ;; *) echo "headless: FAIL a refused --pick booted '$chose'"; exit 1;; esac

# 15c. --seed makes the roll reproducible.  The last-choice file is cleared
#      between the two runs: it is an INPUT to the roll (the exclusion below),
#      so leaving run 1's choice behind would change run 2's candidate set and
#      the test would be measuring the exclusion instead of the seed.
rm -f "$T/choice" "$T/last"
run "$T/menu_seed.ppm" "$T/group.conf" --no-invert --media "$T/media" --seed 7
a=$(cat "$T/choice")
rm -f "$T/choice" "$T/last"
run "$T/menu_seed.ppm" "$T/group.conf" --no-invert --media "$T/media" --seed 7
b=$(cat "$T/choice")
[ "$a" = "$b" ] || { echo "headless: FAIL --seed 7 gave $a then $b"; exit 1; }

# 15d. THE LAST MEMBER IS NEVER ROLLED AGAIN.  This is the property the whole
#      item exists for: a fair coin over three sets would repeat about a third
#      of the time, and a jukebox that plays the same songs twice running is
#      the complaint that filed this.  Ten seeds, every one of them not 4.
for s in 0 1 2 3 4 5 6 7 8 9; do
    rm -f "$T/choice"
    echo 4 > "$T/last"
    run "$T/menu_excl.ppm" "$T/group.conf" --no-invert --media "$T/media" --seed $s
    got=$(cat "$T/choice")
    [ "$got" != "4" ] || { echo "headless: FAIL seed $s rolled the last member (4) again"; exit 1; }
    case "$got" in 3|5) ;; *) echo "headless: FAIL seed $s rolled '$got', not 3 or 5"; exit 1;; esac
done

# 15e. THE LIMITS.  Images and cards are different numbers now: 46 image lines
#      behind one group is two cards and loads, 65 image lines is past the
#      image cap, and 17 plain images is past the CARD cap even though it is
#      well inside the image one.
{ echo "image=/dev/mmcblk0p3|STERN STOCK|the primary"
  echo "group=1-45|BIG JUKEBOX|45 song sets"
  for i in $(seq 1 45); do echo "image=/dev/mmcblk0p3:img$i|SET $i|song set $i"; done
  echo default=0; echo timeout=1; } > "$T/big.conf"
rm -f "$T/choice" "$T/last" "$T/big.log"
run "$T/menu_big.ppm" "$T/big.conf" --no-invert --log "$T/big.log"
grep -q "conf: 46 image line(s) in 2 card(s), 1 group(s)" "$T/big.log" || {
    echo "headless: FAIL 46 images behind one group did not load"; grep "^conf:" "$T/big.log"; exit 1; }
expect "$T/choice" 0
{ for i in $(seq 1 65); do echo "image=/dev/mmcblk0p3:img$i|B$i|x"; done; } > "$T/toomany.conf"
rm -f "$T/choice"
if run "$T/x.ppm" "$T/toomany.conf"; then echo "headless: FAIL 65 image lines accepted"; exit 1; fi
{ for i in $(seq 1 17); do echo "image=/dev/mmcblk0p3:img$i|B$i|x"; done; } > "$T/toomanycards.conf"
rm -f "$T/choice"
if run "$T/x.ppm" "$T/toomanycards.conf" > "$T/cards.out"; then echo "headless: FAIL 17 cards accepted"; exit 1; fi
# the refusal names the CARD cap and both counts, so a builder who hit it can
# see at a glance whether a group would have got them under it
grep -qF "more than 16 cards (17 images, 0 group(s))" "$T/cards.out" || {
    echo "headless: FAIL no card-limit message"; cat "$T/cards.out"; exit 1; }

# 15f. EVERY WAY OF WRITING A GROUP WRONG IS DROPPED, NEVER FATAL.  A machine
#      whose owner mistyped a member list still boots; it just shows a card
#      the mistake did not reach.  Four mistakes in one file: an out-of-range
#      member, image 0 (the primary, which must stay bootable alone), a member
#      a previous group already claimed, and a token that is not a number.
cat > "$T/badgroup.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|the primary
image=/dev/mmcblk0p3:img1|A|first
image=/dev/mmcblk0p3:img2|B|second
group=1-2|FIRST|takes both
group=0,2,99,x|SECOND|nothing left
default=0
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/bad.log"
run "$T/menu_badgroup.ppm" "$T/badgroup.conf" --no-invert --log "$T/bad.log"
expect "$T/choice" 0
for want in "group member 99 names no image line: dropped" \
            "image 0 is the primary and cannot be a member of a consuming group: dropped" \
            "image 2 is already in the group on line 4: dropped" \
            "group member 'x' is not a number: dropped" \
            "group 'SECOND' has no usable member: dropped"; do
    grep -qF "$want" "$T/bad.log" || {
        echo "headless: FAIL missing warning: $want"; grep "^conf:" "$T/bad.log"; exit 1; }
done
grep -q "conf: 3 image line(s) in 2 card(s), 2 group(s)" "$T/bad.log" || {
    echo "headless: FAIL the surviving group did not make two cards"; grep "^conf:" "$T/bad.log"; exit 1; }

# 15g. THE PREVIEW renders the group card, and its stdout line still parses:
#      `highlight` echoes the IMAGE asked for, `card K/M` says where it landed.
rm -f "$T/snap.log"
snap "$T/snap_group.ppm" "$T/group.conf" --media "$T/media" --highlight 4
grep -q "highlight 4 (JUKEBOX) from --highlight, card 4/4 (group JUKEBOX, 3 members)" "$T/snap.out" || {
    echo "headless: FAIL the snapshot line does not name the group"; cat "$T/snap.out"; exit 1; }
grep -q ", pictures " "$T/snap.out" || {
    echo "headless: FAIL the snapshot line lost its pictures tail"; cat "$T/snap.out"; exit 1; }
[ -f "$T/snap_group.ppm" ] || { echo "headless: FAIL no group snapshot written"; exit 1; }
python3 "$HERE/ppm2png.py" "$T/snap_group.ppm" "$T/codeselect_group.png"
python3 "$HERE/ppm2png.py" "$T/menu_group.ppm" "$T/codeselect_menu_group.png"

# 16. A GROUP THAT KEEPS ITS MEMBERS, and a group that is the FIRST card
#     (item 106, reopened 2026-09-10).  David, looking at the tab refusing his
#     list: "why can't the first one be a random group? what if i want
#     RANDOM|CUSTOM1|CUSTOM2? I should be able to add a random at any point."
#     A '+' on the member spec keeps the members' own cards, so one card can
#     offer "surprise me" beside the very builds it rolls between.
cat > "$T/keep.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|the primary
image=/dev/mmcblk0p3:img1|CUSTOM 1|orchestral
image=/dev/mmcblk0p3:img2|CUSTOM 2|standard
group=+1-2|RANDOM|surprise me
default=0
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/keep.log"
run "$T/menu_keep.ppm" "$T/keep.conf" --no-invert --log "$T/keep.log"
# THREE image lines, FOUR cards: the two customs keep their own AND the group
grep -q "conf: 3 image line(s) in 4 card(s), 1 group(s)" "$T/keep.log" || {
    echo "headless: FAIL a keeping group did not leave its members their cards"
    grep "^ *[0-9.]* conf:" "$T/keep.log"; exit 1; }
expect "$T/choice" 0

# 16a. AN IMAGE'S OWN CARD WINS THE HIGHLIGHT.  A kept member has two cards,
#      and the one a player means when they pick that build is its own.
rm -f "$T/choice"; echo 1 > "$T/last"
run "$T/menu_keep2.ppm" "$T/keep.conf" --no-invert --log "$T/keep2.log"
grep -q "highlight 1 (CUSTOM 1) from last choice, card 2/4" "$T/keep2.log" || {
    echo "headless: FAIL a kept member did not highlight its OWN card"
    grep "menu:" "$T/keep2.log"; exit 1; }
expect "$T/choice" 1

# 16b. THE GROUP CARD CAN BE FIRST.  Its line sits above image 0's, and the
#      primary is still image 0 - the two were conflated, and they are not the
#      same thing.  Measured before this was built: the selector already did it.
cat > "$T/first.conf" <<'EOF'
group=+1-2|RANDOM|surprise me
image=/dev/mmcblk0p3|STERN STOCK|the primary
image=/dev/mmcblk0p3:img1|CUSTOM 1|orchestral
image=/dev/mmcblk0p3:img2|CUSTOM 2|standard
default=0
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/first.log"
run "$T/menu_first.ppm" "$T/first.conf" --no-invert --log "$T/first.log"
grep -q "highlight 0 (STERN STOCK) from conf default, card 2/4" "$T/first.log" || {
    echo "headless: FAIL the group card is not first"; grep "menu:" "$T/first.log"; exit 1; }
expect "$T/choice" 0

# 16c. IMAGE 0 MAY BE A MEMBER OF A KEEPING GROUP - the primary still has a
#      card of its own, which is the whole reason the rule existed - and may
#      NOT be one of a consuming group.
cat > "$T/prim.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|the primary
image=/dev/mmcblk0p3:img1|CUSTOM 1|orchestral
group=+0-1|RANDOM|stock or custom
default=0
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/prim.log"
run "$T/menu_prim.ppm" "$T/prim.conf" --no-invert --log "$T/prim.log"
grep -q "conf: 2 image line(s) in 3 card(s), 1 group(s)" "$T/prim.log" || {
    echo "headless: FAIL image 0 was refused by a KEEPING group"
    grep "^ *[0-9.]* conf:" "$T/prim.log"; exit 1; }
sed 's/^group=+0-1/group=0-1/' "$T/prim.conf" > "$T/prim2.conf"
rm -f "$T/choice" "$T/last" "$T/prim2.log"
run "$T/menu_prim2.ppm" "$T/prim2.conf" --no-invert --log "$T/prim2.log"
grep -q "image 0 is the primary and cannot be a member of a consuming group" "$T/prim2.log" || {
    echo "headless: FAIL a CONSUMING group was allowed image 0"
    grep "^conf:" "$T/prim2.log"; exit 1; }

# 16d. THE ROLL EXCLUDES BY DEVICE.  A kept member reached from its OWN card
#      must not be handed straight back by the group a moment later - which an
#      index-only exclusion would do the moment the same build had two indexes.
#      Here image 1 is the last choice, so ten seeds must all give image 2.
for s in 0 1 2 3 4 5 6 7 8 9; do
    rm -f "$T/choice"
    echo 1 > "$T/last"
    run "$T/menu_excl2.ppm" "$T/keep.conf" --no-invert --highlight-card 3 --seed $s
    got=$(cat "$T/choice")
    [ "$got" = "2" ] || { echo "headless: FAIL seed $s rolled '$got', not 2 (the exclusion)"; exit 1; }
done

# 16e. THE CARD THE PLAYER CHOSE IS WHAT COMES BACK, not the build the roll
#      landed on.  A kept member has a card of its own, so remembering only the
#      IMAGE turned "surprise me" into "that one, from now on" after a single
#      power-up: the next boot highlighted the build's own card and the
#      countdown booted it.  The last-choice file carries the card as well now.
rm -f "$T/choice"
printf '1 3\n' > "$T/last"
run "$T/menu_keep3.ppm" "$T/keep.conf" --no-invert --log "$T/keep3.log"
grep -q "card 4/4 (group RANDOM, 2 members)" "$T/keep3.log" || {
    echo "headless: FAIL the random card was not what came back"
    grep "menu:" "$T/keep3.log"; exit 1; }
# ...and it rolled again rather than handing back the build it booted last
expect "$T/choice" 2
[ "$(cat "$T/last")" = "1 3" ] && { echo "headless: FAIL the last file was not rewritten"; exit 1; }
grep -q "^2 3$" "$T/last" || {
    echo "headless: FAIL the last file did not record the CARD it was chosen from"
    cat "$T/last"; exit 1; }
# a file from an older selector is ONE number and still reads: the image alone,
# which resolves to that build's own card (16a)
rm -f "$T/choice"; printf '1\n' > "$T/last"
run "$T/menu_keep4.ppm" "$T/keep.conf" --no-invert --log "$T/keep4.log"
grep -q "highlight 1 (CUSTOM 1) from last choice, card 2/4" "$T/keep4.log" || {
    echo "headless: FAIL a one-number last file did not read as the image"
    grep "menu:" "$T/keep4.log"; exit 1; }

# 16f. default_card= OUTRANKS default=, because a conf carries both and only
#      one of them can be a deliberate answer: every conf the builder writes has
#      a `default=`, and `default_card=` is written only when somebody named a
#      card no image can name.  This is David's own layout: three builds and a
#      RANDOM card over the last two, powering up unattended on the random one.
cat > "$T/dcard.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|the primary
image=/dev/mmcblk0p3:img1|CUSTOM 1|orchestral
image=/dev/mmcblk0p3:img2|CUSTOM 2|standard
group=+1-2|RANDOM|pick one or let it roll
default=0
default_card=3
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/dcard.log"
run "$T/menu_dcard.ppm" "$T/dcard.conf" --no-invert --log "$T/dcard.log"
grep -q "from conf default_card, card 4/4 (group RANDOM, 2 members)" "$T/dcard.log" || {
    echo "headless: FAIL default_card did not outrank default"
    grep "menu:" "$T/dcard.log"; exit 1; }
got=$(cat "$T/choice")
[ "$got" = "1" ] || [ "$got" = "2" ] || {
    echo "headless: FAIL an unattended power-up on the random card chose '$got'"; exit 1; }
# ...and the SECOND power-up comes back to the random card and rolls the other
# one, which is the whole point of the layout
rm -f "$T/choice"
run "$T/menu_dcard2.ppm" "$T/dcard.conf" --no-invert --log "$T/dcard2.log"
grep -q "from last choice, card 4/4 (group RANDOM, 2 members)" "$T/dcard2.log" || {
    echo "headless: FAIL the second power-up left the random card"
    grep "menu:" "$T/dcard2.log"; exit 1; }
second=$(cat "$T/choice")
[ "$second" != "$got" ] || {
    echo "headless: FAIL two power-ups in a row booted image $got twice"; exit 1; }
# without default_card the same conf powers up on the image default= names
sed '/^default_card=/d' "$T/dcard.conf" > "$T/dcard3.conf"
rm -f "$T/choice" "$T/last"
run "$T/menu_dcard3.ppm" "$T/dcard3.conf" --no-invert --log "$T/dcard3.log"
grep -q "highlight 0 (STERN STOCK) from conf default, card 1/4" "$T/dcard3.log" || {
    echo "headless: FAIL default= stopped working without default_card="
    grep "menu:" "$T/dcard3.log"; exit 1; }
expect "$T/choice" 0

# 16g. --loading-out: the LOADING frame out of a SNAPSHOT, which is how the
#      app's preview shows what pressing START does.  It is the one moment a
#      random card tells the player which build they got, so it shows THAT
#      BUILD's picture and subtitle - not the card's own.  Nothing else of the
#      confirm happens: no choice file, no last file, no boot.
cat > "$T/ldg.conf" <<'EOF'
image=p3|STERN STOCK|the primary|art0.png||
image=p7|CUSTOM 1|orchestral|art1.png||
group=+0-1|RANDOM|surprise me|art0.png||
default=0
timeout=1
EOF
rm -f "$T/choice" "$T/last" "$T/ldg.loading.ppm" "$T/ldg.log"
snap "$T/ldg.ppm" "$T/ldg.conf" --media "$T/media" --highlight-card 2      --loading-out "$T/ldg.loading.ppm" --pick 1 --log "$T/ldg.log" || {
    echo "headless: FAIL --loading-out exit $?"; cat "$T/snap.out"; exit 1; }
[ -f "$T/ldg.loading.ppm" ] || { echo "headless: FAIL no LOADING frame written"; exit 1; }
[ ! -f "$T/choice" ] && [ ! -f "$T/last" ] || {
    echo "headless: FAIL --loading-out wrote a choice/last file"; exit 1; }
grep -qF "loading: $T/ldg.loading.ppm 1360x768, card 3 boots image 1 (CUSTOM 1)" "$T/snap.out" || {
    echo "headless: FAIL the loading line"; cat "$T/snap.out"; exit 1; }
# THE PICKED BUILD'S OWN PICTURE, not the card's: image 1's art is 2060C0 and
# the group's is art0.png (C03040), so the two are told apart by colour alone
band "$T/ldg.loading.ppm" 400 200 960 380 2060C0
if band "$T/ldg.loading.ppm" 400 200 960 380 C03040 2>/dev/null; then
    echo "headless: FAIL the loading frame showed the CARD's picture"; exit 1; fi
# ...and the SUBTITLE, which is where a jukebox keeps the difference: its
# members are one title with different song sets, so the title alone says the
# same thing whichever one the roll landed on.  The same frame with the
# subtitle taken out of the conf must not come out the same picture.
sed 's/^image=p7|CUSTOM 1|orchestral|/image=p7|CUSTOM 1||/' "$T/ldg.conf" > "$T/ldg3.conf"
rm -f "$T/choice" "$T/last"
snap "$T/ldg3.ppm" "$T/ldg3.conf" --media "$T/media" --highlight-card 2 \
     --loading-out "$T/ldg3.loading.ppm" --pick 1
cmp -s "$T/ldg.loading.ppm" "$T/ldg3.loading.ppm" && {
    echo "headless: FAIL the member's subtitle is not on the LOADING frame"; exit 1; }
python3 "$HERE/ppm2png.py" "$T/ldg.loading.ppm" "$T/codeselect_loading_group.png"
rm -f "$T/choice" "$T/last"
snap "$T/ldg2.ppm" "$T/ldg.conf" --media "$T/media" --highlight-card 0      --loading-out "$T/ldg2.loading.ppm"
grep -qF "card 1 boots image 0 (STERN STOCK)" "$T/snap.out" || {
    echo "headless: FAIL an ordinary card's loading frame"; cat "$T/snap.out"; exit 1; }
band "$T/ldg2.loading.ppm" 400 200 960 380 C03040

# 16h. HOW A RANDOM CARD PICKS, and the preview picking the same way.  The
#      word sits in the member spec: `any` (dice, repeats and all), `not-last`
#      (never the one it booted last - the default, and with two members that
#      alternates for ever) and `shuffle` (every member once before any of them
#      comes round again).  --roll-state is the roll's memory for a SNAPSHOT:
#      read before and written after, so a preview rolls exactly as the machine
#      does without touching the machine's own file.
mkroll() {  # mkroll WORD - the 3-member JUKEBOX conf, picking that way
    sed "s#^group=3-5|#group=$1:3-5|#" "$T/group.conf" > "$T/roll.conf"
}
rollonce() {  # rollonce STATE -> the image it rolled
    rm -f "$T/choice" "$T/last"
    snap "$T/rl.ppm" "$T/roll.conf" --media "$T/media" --highlight-card 3 \
         --loading-out "$T/rl.loading.ppm" --roll-state "$1"
    grep -oE 'boots image [0-9]+' "$T/snap.out" | head -1 | awk '{print $3}'
}
# SHUFFLE deals all three before any of them comes round again
mkroll shuffle
rm -f "$T/roll.state"
got=$( { rollonce "$T/roll.state"; rollonce "$T/roll.state"; rollonce "$T/roll.state"; } | sort | tr '\n' ' ')
[ "$got" = "3 4 5 " ] || {
    echo "headless: FAIL shuffle dealt '$got', not each of 3 4 5 once"; exit 1; }
grep -q "^bag0=" "$T/roll.state" || {
    echo "headless: FAIL the deck was not written to the roll state"
    cat "$T/roll.state"; exit 1; }
# ...and the fourth reshuffles rather than coming out empty
fourth=$(rollonce "$T/roll.state")
case "$fourth" in 3|4|5) ;; *) echo "headless: FAIL the reshuffle gave '$fourth'"; exit 1;; esac
# NOT-LAST never repeats the one before it
mkroll not-last
rm -f "$T/roll.state3"
prev=""
for k in 1 2 3 4 5 6; do
    now=$(rollonce "$T/roll.state3")
    [ "$now" != "$prev" ] || { echo "headless: FAIL not-last repeated image $now"; exit 1; }
    grep -q "(not-last)" "$T/snap.out" || {
        echo "headless: FAIL the log does not say how it picked"; exit 1; }
    prev=$now
done
# ANY may repeat - it is the dice - and considers every member every time
mkroll any
rm -f "$T/roll.state4"
rollonce "$T/roll.state4" > /dev/null
grep -q "rolled from JUKEBOX (any): 3 candidates" "$T/snap.out" || {
    echo "headless: FAIL 'any' did not consider every member"; cat "$T/snap.out"; exit 1; }

# a word nobody knows is dropped out loud, and the card still works
sed 's#^group=any:3-5|#group=sideways:3-5|#' "$T/roll.conf" > "$T/roll5.conf"
rm -f "$T/choice" "$T/last"
rm -f "$T/choice" "$T/last"
snap "$T/rl.ppm" "$T/roll5.conf" --media "$T/media" --highlight-card 3 \
     --loading-out "$T/rl.loading.ppm" --log "$T/roll5.log"
grep -q "is not any / not-last / shuffle" "$T/roll5.log" || {
    echo "headless: FAIL an unknown picking rule was silent"; grep conf: "$T/roll5.log"; exit 1; }
grep -q "rolled from JUKEBOX (not-last)" "$T/snap.out" || {
    echo "headless: FAIL the default did not stand in"; cat "$T/snap.out"; exit 1; }

# 16i. A SHUFFLE NEVER HANDS BACK THE ONE IT JUST BOOTED EITHER, including one
#      booted from the member's OWN card.  A KEEPING group's builds are
#      reachable two ways, and one reached the other way is NOT in this
#      group's bag, so the deck alone did not rule it out - which is what the
#      dialog now promises for a shuffle, since `Never the one it booted last`
#      is a tick greyed on under it rather than a rule of its own (BEN,
#      PAD-185: "the last option by itself does not make sense to stand on its
#      own").  A CONSUMING group cannot tell the difference: the only way to
#      have booted a member is to have been dealt it, and that put it in the
#      bag.
cat > "$T/keep.conf" <<'EOF'
image=/dev/mmcblk0p3|STERN STOCK|the primary|art0.png||
image=/dev/mmcblk0p3:img1|CUSTOM A|first custom build|art1.png||
image=/dev/mmcblk0p3:img2|CUSTOM B|second custom build|art2.png||
group=+shuffle:1-2|SURPRISE ME|rolls between the two above|art0.png||
default=0
timeout=1
EOF
for m in 1 2; do
    rm -f "$T/choice" "$T/last"
    printf '%s 0\n' "$m" > "$T/keep.state"
    snap "$T/keep.ppm" "$T/keep.conf" --media "$T/media" --highlight-card 3 \
         --loading-out "$T/keep.loading.ppm" --roll-state "$T/keep.state"
    got=$(grep -oE 'boots image [0-9]+' "$T/snap.out" | head -1 | awk '{print $3}')
    grep -q "rolled from SURPRISE ME (shuffle): 1 candidate" "$T/snap.out" || {
        echo "headless: FAIL a shuffle still offered image $m, booted from its own card"
        cat "$T/snap.out"; exit 1; }
    [ "$got" != "$m" ] || {
        echo "headless: FAIL a shuffle handed image $m straight back"
        cat "$T/snap.out"; exit 1; }
done

# 17. THE CAROUSEL'S ARROWS and heading= (PAD-135).  Two chevrons in the
# margins beside the cards, in the heading colour, and ONLY when the cards do
# not all fit: a four-card menu reaches every card without scrolling, so an
# arrow there would point at nothing.  The bands are the apex of each chevron
# (x 28-40 on the left, 1320-1334 on the right, centred on the card row at
# y 370) - background everywhere else, so presence and absence are both
# readable off the same two boxes.
nband() {   # nband PPM X0 Y0 X1 Y1 RRGGBB - NO pixel of that colour in there
    if band "$@" >/dev/null 2>&1; then
        echo "headless: FAIL $1 has $6 inside [$2,$3]..[$4,$5]"; exit 1
    fi
}
band "$T/menu_five.ppm" 28 360 40 380 E8ECF1          # the left arrow...
band "$T/menu_five.ppm" 1320 360 1334 380 E8ECF1      # ...and the right one
nband "$T/menu_four.ppm" 28 360 40 380 E8ECF1         # four cards all fit: none
nband "$T/menu_four.ppm" 1320 360 1334 380 E8ECF1
# heading=: somebody's own line across the top, and an empty one leaves it bare.
# The heading band is the text's own row (y 60-100), which is background until
# a heading is drawn into it.
rm -f "$T/snap.log"
snap "$T/snap_head.ppm" "$T/three.conf"
band "$T/snap_head.ppm" 300 60 1060 100 E8ECF1        # the built-in line is there
{ cat "$T/three.conf"; echo "heading=THE BEATLES JUKEBOX"; } > "$T/head.conf"
snap "$T/snap_head2.ppm" "$T/head.conf"
band "$T/snap_head2.ppm" 300 60 1060 100 E8ECF1
{ cat "$T/three.conf"; echo "heading="; } > "$T/nohead.conf"
snap "$T/snap_nohead.ppm" "$T/nohead.conf"
nband "$T/snap_nohead.ppm" 300 60 1060 100 E8ECF1     # ...and 'heading=' is bare
# a heading far too wide for the glass is cut, never spilled off both edges
{ cat "$T/three.conf"
  echo "heading=THIS HEADING IS FAR TOO LONG FOR ANY PANEL AND HAS TO BE CUT DOWN TO THE GLASS INSTEAD OF RUNNING OFF BOTH EDGES OF IT"; } > "$T/widehead.conf"
snap "$T/snap_widehead.ppm" "$T/widehead.conf"
nband "$T/snap_widehead.ppm" 0 60 20 100 E8ECF1       # nothing in the left margin
nband "$T/snap_widehead.ppm" 1340 60 1359 100 E8ECF1  # ...nor the right
band "$T/snap_widehead.ppm" 300 60 1060 100 E8ECF1    # but the line is drawn

# 18. THE TWO LINES UNDER THE CARDS ARE THE OWNER'S (BEN, PAD-190: "have an
# option to hide the '< x / y >' line" and "change this text in case you want
# something like 'Launching' or 'Booting'").  The counter's own band is the
# text's row (y 604-630, centred on the glass) and the FOOTER line under it
# (y 636-664) is the control: counter=off must take the one and leave the
# other.  A word this build does not know leaves the line drawn and says so -
# a typo in a conf must never take something off a machine's glass in silence.
snap "$T/snap_count.ppm" "$T/five.conf"
band "$T/snap_count.ppm" 560 604 800 630 7D8794       # drawn when nothing says otherwise
{ cat "$T/five.conf"; echo "counter=off"; } > "$T/nocount.conf"
snap "$T/snap_nocount.ppm" "$T/nocount.conf"
nband "$T/snap_nocount.ppm" 560 604 800 630 7D8794    # ...and gone when asked
band "$T/snap_nocount.ppm" 300 636 1060 664 7D8794    # the footer line is untouched
rm -f "$T/snap.log"
{ cat "$T/five.conf"; echo "counter=maybe"; } > "$T/badcount.conf"
snap "$T/snap_badcount.ppm" "$T/badcount.conf"
band "$T/snap_badcount.ppm" 560 604 800 630 7D8794
grep -q "counter=maybe is not 'on' or 'off'" "$T/snap.log" || {
    echo "headless: FAIL a counter= this build does not know was not warned about"
    grep counter "$T/snap.log"; exit 1; }
# countdown_word=: the first word of the countdown line.  The LIVE menu says
# what it drew ('menu text:'), which is the line a support question is
# answered from, and the countdown band proves the line is still there.
{ cat "$T/nine.conf"; echo "countdown_word=Launching"; } > "$T/word.conf"
rm -f "$T/choice" "$T/last" "$T/word.log"
run "$T/menu_word.ppm" "$T/word.conf" --no-invert --media "$T/media" --anim-frame 1 --log "$T/word.log"
grep -q 'menu text: counter on, countdown word "Launching"' "$T/word.log" || {
    echo "headless: FAIL countdown_word= is not what the menu drew"; grep "menu text" "$T/word.log"; exit 1; }
band "$T/menu_word.ppm" 300 684 1060 722 FFC42D       # 'Launching HEISEI BUILD 4 in 1 s'
# ...and an empty one is a CHOICE: the countdown names the game and the
# seconds with no word in front of it, and the line is still drawn
{ cat "$T/nine.conf"; echo "countdown_word="; echo "counter=off"; } > "$T/noword.conf"
rm -f "$T/choice" "$T/last" "$T/noword.log"
run "$T/menu_noword.ppm" "$T/noword.conf" --no-invert --media "$T/media" --anim-frame 1 --log "$T/noword.log"
grep -q 'menu text: counter off, countdown word ""' "$T/noword.log" || {
    echo "headless: FAIL 'countdown_word=' did not reach the menu as no word at all"
    grep "menu text" "$T/noword.log"; exit 1; }
band "$T/menu_noword.ppm" 300 684 1060 722 FFC42D
nband "$T/menu_noword.ppm" 560 604 800 630 7D8794
# THE LOADING FRAME SAYS THE OWNER'S WORD TOO (BEN, PAD-195: "Loading
# Beatlemania in 30 s" became "LOADING Beatlemania..." once it was picked).
# A word of their own opens that frame; our "starting" and no word at all
# keep the capitals, byte for byte what a card that never changed it drew.
{ cat "$T/nine.conf"; echo "countdown_word=starting"; } > "$T/stockword.conf"
rm -f "$T/choice" "$T/last"
run "$T/menu_stockword.ppm" "$T/stockword.conf" --no-invert --media "$T/media" --anim-frame 1
rm -f "$T/choice" "$T/last"
run "$T/menu_plain.ppm" "$T/nine.conf" --no-invert --media "$T/media" --anim-frame 1
cmp -s "$T/menu_plain.ppm.loading.ppm" "$T/menu_stockword.ppm.loading.ppm" || {
    echo "headless: FAIL countdown_word=starting changed the LOADING frame"; exit 1; }
cmp -s "$T/menu_plain.ppm.loading.ppm" "$T/menu_noword.ppm.loading.ppm" || {
    echo "headless: FAIL 'countdown_word=' changed the LOADING frame"; exit 1; }
cmp -s "$T/menu_plain.ppm.loading.ppm" "$T/menu_word.ppm.loading.ppm" && {
    echo "headless: FAIL countdown_word=Launching is not on the LOADING frame"; exit 1; }
# A COUNTDOWN WORD LONGER THAN THE 'press START to boot' LINE is what the
# size is measured from now, so it is shrunk and cut to the glass like any
# other text that is not ours - never run off both edges of it.
{ cat "$T/nine.conf"
  echo "countdown_word=NOW LAUNCHING THE GAME YOU CHOSE WITH THE FLIPPER BUTTONS, PLEASE WAIT"; } > "$T/longword.conf"
rm -f "$T/choice" "$T/last"
run "$T/menu_longword.ppm" "$T/longword.conf" --no-invert --media "$T/media" --anim-frame 1
band "$T/menu_longword.ppm" 300 684 1060 722 FFC42D
nband "$T/menu_longword.ppm" 0 684 20 722 FFC42D      # nothing in the left margin
nband "$T/menu_longword.ppm" 1340 684 1359 722 FFC42D # ...nor the right

# 18a. THE INSTRUCTIONS LINE IS THE OWNER'S TOO (BEN, PAD-190 round 2: "can
# you extend this to make the instructions also customizable and/or
# visible?").  Its band is the footer's own row (y 636-664, FOOTER colour);
# the counter above it (y 604-630) and the countdown below (y 684-722, in the
# COUNTDOWN colour) are the controls - footer= must move neither.
snap "$T/snap_foot.ppm" "$T/five.conf"
band "$T/snap_foot.ppm" 300 636 1060 664 7D8794       # our own wording, drawn
{ cat "$T/five.conf"; echo "footer=FLIPPERS pick a game    START plays it"; } > "$T/ownfoot.conf"
snap "$T/snap_ownfoot.ppm" "$T/ownfoot.conf"
band "$T/snap_ownfoot.ppm" 300 636 1060 664 7D8794    # ...and somebody else's
cmp -s "$T/snap_foot.ppm" "$T/snap_ownfoot.ppm" && {
    echo "headless: FAIL footer= did not change the instructions line"; exit 1; }
band "$T/snap_ownfoot.ppm" 560 604 800 630 7D8794     # the counter is untouched
band "$T/snap_ownfoot.ppm" 300 684 1060 722 FFC42D    # ...and so is the countdown
# ...and an EMPTY one is a choice, exactly as an empty heading= is: no line
{ cat "$T/five.conf"; echo "footer="; } > "$T/nofoot.conf"
snap "$T/snap_nofoot.ppm" "$T/nofoot.conf"
nband "$T/snap_nofoot.ppm" 300 636 1060 664 7D8794
band "$T/snap_nofoot.ppm" 560 604 800 630 7D8794      # the counter stays
band "$T/snap_nofoot.ppm" 300 684 1060 722 FFC42D     # ...and the countdown
# a card that never set the key draws exactly what it always drew
{ cat "$T/five.conf"; echo "heading=SELECT GAME CODE"; } > "$T/samefoot.conf"
snap "$T/snap_samefoot.ppm" "$T/samefoot.conf"
cmp -s "$T/snap_foot.ppm" "$T/snap_samefoot.ppm" || {
    echo "headless: FAIL an unrelated key moved the instructions line"; exit 1; }
# instructions far too wide for the glass are shrunk and cut, never spilled
{ cat "$T/five.conf"
  echo "footer=PRESS THE LEFT OR RIGHT FLIPPER BUTTON ON THE SIDE OF THE CABINET TO CHOOSE A GAME AND THEN PRESS THE START BUTTON ON THE FRONT TO BOOT IT"; } > "$T/widefoot.conf"
snap "$T/snap_widefoot.ppm" "$T/widefoot.conf"
band "$T/snap_widefoot.ppm" 300 636 1060 664 7D8794
nband "$T/snap_widefoot.ppm" 0 636 20 664 7D8794      # nothing in the left margin
nband "$T/snap_widefoot.ppm" 1340 636 1359 664 7D8794 # ...nor the right
# the LIVE menu says which of the three it drew, on the line the other two
# lines under the cards already report themselves on
{ cat "$T/nine.conf"; echo "footer=FLIPPERS choose    START boots"; } > "$T/footlog.conf"
rm -f "$T/choice" "$T/last" "$T/foot.log"
run "$T/menu_ownfoot.ppm" "$T/footlog.conf" --no-invert --media "$T/media" --anim-frame 1 --log "$T/foot.log"
grep -q "instructions the conf's own" "$T/foot.log" || {
    echo "headless: FAIL footer= is not on the menu text line"; grep "menu text" "$T/foot.log"; exit 1; }
rm -f "$T/choice" "$T/last" "$T/nofoot.log"
{ cat "$T/nine.conf"; echo "footer="; } > "$T/nofootlog.conf"
run "$T/menu_nofoot.ppm" "$T/nofootlog.conf" --no-invert --media "$T/media" --anim-frame 1 --log "$T/nofoot.log"
grep -q "instructions off" "$T/nofoot.log" || {
    echo "headless: FAIL 'footer=' is not on the menu text line"; grep "menu text" "$T/nofoot.log"; exit 1; }
rm -f "$T/choice" "$T/last" "$T/ourfoot.log"
run "$T/menu_ourfoot.ppm" "$T/nine.conf" --no-invert --media "$T/media" --anim-frame 1 --log "$T/ourfoot.log"
grep -q "instructions the menu's own" "$T/ourfoot.log" || {
    echo "headless: FAIL a card with no footer= is not reported as ours"; grep "menu text" "$T/ourfoot.log"; exit 1; }

python3 "$HERE/ppm2png.py" "$T/menu.ppm.loading.ppm" "$T/codeselect_loading.png"
# THE SERVICE MENUS' BOOT MENU / BOOT MENU TIMER (PR #53): with images.conf menu_rows=on the card's one value
# (padmenu.so's file, CODESELECT_BOOT_FILE here) wins over boot_menu= and timeout= at power-up; without it the file is
# never read. No --timeout here: the countdown is the case's. `timeout 60` so a countdown not applied fails, not hangs.
bootrows() {   # bootrows NAME CONF-LINES FILE-TEXT LAST
    printf 'image=p3|A|one\nimage=p7|B|two\ndefault=0\n%b' "$2" > "$T/rows_$1.conf"
    printf '%b' "$3" > "$T/rows_$1.boot"
    rm -f "$T/choice" "$T/last" "$T/rows.log"
    [ -z "$4" ] || printf '%s\n' "$4" > "$T/last"
    timeout 60 "$QEMU" -L "$ROOT" -E CODESELECT_BOOT_FILE="$T/rows_$1.boot" -E CODESELECT_MENU_FLAG="$T/no-flag" \
        "$BIN" --headless "$T/rows_$1.ppm" --conf "$T/rows_$1.conf" --input none --out "$T/choice" \
        --last "$T/last" --log "$T/rows.log" --font "$FONT" --audio none --no-invert \
        || { echo "headless: FAIL boot rows $1: the selector did not finish"; cat "$T/rows.log"; exit 1; }
}
says() {   # says NAME TEXT: the run's log has TEXT
    grep -qF "$2" "$T/rows.log" || { echo "headless: FAIL boot rows $1: no '$2'"; cat "$T/rows.log"; exit 1; }
}
saysnot() {
    ! grep -qF "$2" "$T/rows.log" || { echo "headless: FAIL boot rows $1: '$2'"; cat "$T/rows.log"; exit 1; }
}
# Off from a game's menu, on a card built with the menu shown: hidden, and the last game played boots
bootrows off 'boot_menu=flipper\nmenu_rows=on\ntimeout=0\n' 'menu 0\n' 1
says off "boot menu: the service menu says Off (hidden)"
says off "boot menu hidden: no right flipper - booting card 2"
expect "$T/choice" 1
# On and a 2 s timer, on a card built hidden with no countdown: the menu shows and counts down
bootrows on 'boot_menu=hidden\nmenu_rows=on\ntimeout=0\n' 'menu 1\ntimer 2\n' ''
says on "boot menu: the service menu says On (shown)"
says on "boot menu: the service menu's timer, 2 s"
saysnot on "boot menu hidden:"
expect "$T/choice" 0
# no menu_rows= (the tab's "Boot menu, always"): the file says Off and 0, the card's own menu and countdown hold
bootrows always 'boot_menu=flipper\ntimeout=2\n' 'menu 0\ntimer 0\n' ''
saysnot always "the service menu"
saysnot always "boot menu hidden:"
expect "$T/choice" 0
echo "headless: ok the service menus' boot menu rows (off, on, always)"

python3 "$HERE/ppm2png.py" "$T/menu_default1.ppm" "$T/codeselect_menu_default1.png"
python3 "$HERE/ppm2png.py" "$T/menu_invert.ppm" "$T/codeselect_menu_invert.png" --rot180-of "$T/menu.ppm"
python3 "$HERE/ppm2png.py" "$T/menu_three.ppm" "$T/codeselect_menu_three.png"
python3 "$HERE/ppm2png.py" "$T/menu_four.ppm" "$T/codeselect_menu_four.png"
python3 "$HERE/ppm2png.py" "$T/menu_media.ppm" "$T/codeselect_menu_media.png"
python3 "$HERE/ppm2png.py" "$T/menu_media.ppm.loading.ppm" "$T/codeselect_loading_media.png"
python3 "$HERE/ppm2png.py" "$T/menu_media_invert.ppm" "$T/codeselect_menu_media_invert.png" --rot180-of "$T/menu_media.ppm"
python3 "$HERE/ppm2png.py" "$T/menu_missing.ppm" "$T/codeselect_menu_missing.png"
python3 "$HERE/ppm2png.py" "$T/menu_five.ppm" "$T/codeselect_menu_five.png"
python3 "$HERE/ppm2png.py" "$T/menu_nine.ppm" "$T/codeselect_menu_nine.png"
python3 "$HERE/ppm2png.py" "$T/menu_nineanim.ppm" "$T/codeselect_menu_nineanim.png"
echo "headless: OK (frames in $T/*.png, font $FONT)"
