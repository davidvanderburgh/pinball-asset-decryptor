# codeselect — a boot-time code selector for Spike 2 (item 90)

*Behaviour and file formats. The mechanism facts (wire protocol, GL recipe,
card geometry, validation) are folded in below as they are established. Its history is item 90 in the old task queue,
frozen since 2026-09-27; later work on it is in PAD-n tickets.*

## What David asked for

One SD card that carries several complete game images for one machine, and a
menu at power-up that lets the player pick which one boots — flippers move the
highlight, START or the lockdown-bar ACTION button confirms — so a machine can
run the stock Stern code or a
custom build (TMNT 1987 today; the Heisei Godzilla builds, normal and
orchestra, next) without swapping cards. The stock image has to keep passing
Stern's game validation and keep working with Insider Connected.

## Behaviour on the machine

1. Power on. u-boot, kernel and rootfs come up exactly as on a stock card
   (p1 and p2 are byte-for-byte Stern's). `boot_display` shows the Stern
   splash as usual.
2. `/etc/init.d/game` reaches its launch section, does its own
   `pkill boot_display`, and — the one added line — runs
   `/usr/local/codeselect/select.sh` if it exists.
3. `select.sh` runs `codeselect`, which owns the LCD until a choice is made:
   * A dark full-screen menu: title line, one card per image (name, version
     line, a short blurb), the highlighted card framed, and a footer with the
     controls and a countdown.
   * LEFT / RIGHT FLIPPER moves the highlight (wraps). Service **-** / **+**
     on the coin door do the same, as a fallback that needs no node bus.
   * START, the ACTION button on the lockdown bar (the one a thumb is
     already resting on), or Service Select confirms. When the countdown
     reaches zero the
     highlighted image boots by itself, so an unattended power-up still
     boots — the default highlight is the image that booted last time
     (`/data/codeselect.last`), falling back to the config's `default`.
   * `codeselect` exits with the chosen image's index; nothing else.
4. `select.sh` remounts `/games` from that image's partition (the primary
   image is already there from fstab, so index 0 is a no-op), records the
   choice in `/data/codeselect.last`, and returns.
5. Stern's own lines follow, untouched: `conagent_monitor`, `game_monitor`,
   `update`. The game finds its directory through `/games/game` exactly as it
   always has.

If anything in step 3 fails (program missing, exits non-zero, cannot open the
display or the bus), `select.sh` says so on the console and boots the primary
image — the card degrades to a stock card, never to a brick. The card log
(`/dump/log/codeselect.log`) is a development switch: only a card built with
`mkmulticard.py --debug-log` carries the `log=` line that turns it on, and
even then a boot starts the file afresh (the previous boot's kept as `.1`)
and writes at most 1 MiB, so no number of boots can fill the card.

## Behaviour in the emulator (the proof of concept)

`PAD_CARD=<multi-image .raw> watch.sh` — the same rootfs, the
same chroot, the same GL bridge window: the selector draws in the game window,
the keyboard flipper keys move the highlight, `1` (START) or Space (ACTION)
confirms, and the run continues into the chosen image's game exactly as a
plain card run does.
The validation oracle is the same one the rig already uses: the Tech Alerts /
attract screen past 90 s with no `GAME VALIDATION ERROR` line, read by the
screen oracle and by a screenshot.

`PAD_SELECT` NEED NOT BE SET (2026-09-02). It is a three-way switch: UNSET
asks the CARD — `parts.py --multiboot`, the one definition of a multi-boot
card (the rootfs holds `/usr/local/codeselect/codeselect` and its
`images.conf` names two or more images) — `1` forces the menu on whatever the
card looks like, and `0` forces it off. watch.sh decides once, at the top of
the run, says what it decided and why, and exports the resolved `1`/`0` to
run_game.sh so the two cannot disagree; the app's Boot selector tickbox shows
the same answer and is the override. David asked for it in those words: "if it
has multi-boot, i expect to see the multi-boot screen."

## Card layout

| part | type | content | from |
|---|---|---|---|
| p1 | FAT (0x0c) | zImage + dtb | primary image, verbatim |
| p2 | ext4 | rootfs + `/usr/local/codeselect/` (+ `media/`) + patched `/etc/init.d/game` | primary image, then patched |
| p3 | ext4 | games partition of image 0 (the primary) | verbatim (validator bypassed when asked) |
| p4 | extended | grown to the end of the card | — |
| p5 | ext4 | `/data` | primary image, verbatim |
| p6 | ext4 | `/dump` | primary image, verbatim |
| p7 | ext4 | `parts` layout: image 1's games partition verbatim. `multi` layout: one filesystem holding `img1/`, `img2/`, … each a complete games tree | see below |

p1/p2 keep u-boot's `root=/dev/mmcblk0p2` and the FAT load valid; p3/p5/p6
keep fstab valid; the extra images are only ever reached by `select.sh`.

**The card's kernel exposes p1..p7 only** (i.MX6 3.14, `CONFIG_MMC_BLOCK_MINORS=8`;
found in review), so there is room for exactly one extra *partition*. Two
layouts, chosen by `--layout auto`:

* `parts` (one extra image): p7 = that image's games partition copied verbatim
  (byte-verified). Two 8G images need ≈14.7 GB, a 16 GB card.
* `multi` (two or more extras): p7 = one ext4 filesystem built with `mke2fs -d`
  from `debugfs rdump`s of each extra's games partition, `img1/ … imgK/`, each
  a complete tree (`spk/`, `<title>/`, the `game`/`conagent`/`data` symlinks,
  ownership restored). Sized to the used bytes + 10 % + 256 MiB. Device tokens
  are `/dev/mmcblk0p7:imgN`; `select.sh` mounts p7 under `/mnt/multi` and
  bind-mounts the chosen subdirectory over `/games` (no rw remount). Three 8G
  images ≈17.2 GB, a 32 GB card.

## Validation on the machine (David's first flash, 2026-09-01)

The card booted and selected perfectly on the TMNT Pro, but a GAME VALIDATION
ERROR showed on both images. `mkmulticard.py bypass --dry-run` on that card
read the stock image as ARMED and the 1987 image as already bypassed: the game
grades itself per build stamp into the board NVRAM, and the two 1.59.0 images
share that state, so the armed stock image tainted both. Every image on a
multi card therefore gets the same treatment the Insider-clean 1987 card has:
`valpatch.find_validation_exec` (a signature match, no fixed address) and a
4-byte `bx lr` at the validator's entry, with the game's `.sidx` record
refreshed so `spk` still accepts the file at update time. `build
--bypass-validation` does it for every games tree (the app always passes it: since item 98's
round two the bypass also ignores the saved grades at boot, so a latched error clears - proven on
the TMNT; the tool's `update --restore-validation` puts the stock game back), `bypass --card` retrofits a
built card in seconds, and `verify` reports the state per tree. The July 2026
hardware test of that patch is what makes this Insider-safe.

## Files on the card

```
/usr/local/codeselect/codeselect      the ARM program (EGL/GLES2 menu + input + sound)
/usr/local/codeselect/select.sh       the hook: run the menu, remount /games
/usr/local/codeselect/images.conf     one line per image (below)
/usr/local/codeselect/font.ttf        DejaVu Sans Bold (Bitstream Vera licence)
/usr/local/codeselect/media/          art PNGs, animated GIFs, WAVs (flat, <= 96 MB)
/etc/init.d/game                      stock script + one guarded hook line
/usr/local/codeselect/media/          art<N>.png, anim<N>.gif, music<N>.wav, confirm<N>.wav, move.wav, confirm.wav (optional, <= 96 MB)
```

`images.conf` v2 — plain text, `#` comments,
`image=<device>|<title>|<subtitle>|<art>|<anim>|<music>|<confirm>` one per
image (index = order, 0-based; fields 4-7 optional media file names in the
media directory, 3-field and 6-field lines stay valid; up to 16 images),
plus `default=`, `timeout=` (0 = wait for START/ACTION), an optional
`font=`, `media=` (default
`/usr/local/codeselect/media`), `backdrop=` (a PNG behind the whole
menu, none by default), `soundtrack=` (a WAV looped under the whole menu,
none by default), `sound_move=`, `sound_confirm=` (the confirm
sound for every image that names no `<confirm>` of its own), `volume=`
(0-100 software gain, default 50 - or `machine`: the machine's own MASTER
VOLUME SETTING, read off the card's `/data/nv/<title>/NVM` mirror by nvm.c,
with `machine_volume=<store>|<sha1 key>|<factory 0-63>` saying where and
what; `--volume` still wins) and the optional hardware-only
`mixer_volume=` (0-63, the game's codec curve on the ALSA `PCM` control;
untouched when absent). `<device>` is `/dev/mmcblk0p3`, `/dev/mmcblk0p7`
(the parts layout) or `/dev/mmcblk0p7:img2` (the multi layout: a partition
plus the subdirectory holding a complete games tree); `p3`, `p7`, `p7:img2`
in the emulator. Unknown keys are ignored.

```
image=/dev/mmcblk0p3|STERN 1.59.0|Original Stern code|art0.png||
image=/dev/mmcblk0p7|TMNT 1987|1987 cartoon upscale (1.59.0)|art1.png|anim1.gif|music1.wav|confirm1.wav
sound_move=move.wav
sound_confirm=confirm.wav
volume=50
default=0
timeout=15
font=/usr/local/codeselect/font.ttf
```

The builder writes this file (and `media/`, from `selectmedia.py`'s
`media.json`); David can edit the names.

## The selector program

Built and tested in `tools/spike2_emu/codeselect/` (README.md there has the
full CLI, the log lines and the test list). What it is:

* C (the rootfs libstdc++ is GLIBCXX_3.4.20, gcc 13's C++ cannot link),
  cross-compiled with the rootfs used as the sysroot by hand (recipe D:
  `-nostdinc -isystem $ROOT/usr/include`, rootfs crt objects, `-nostdlib`,
  `-l:libc.so.6 libc_nonshared.a -l:libm.so.6 -l:libgcc_s.so.1`), so the
  binary demands at most GLIBC_2.17 and NEEDs only `libEGL.so.1
  libGLESv2.so.2 libc.so.6 libm.so.6 libgcc_s.so.1` - the rig's bridge shims
  in the emulator, Vivante's blobs on the machine, same exported names. The
  Makefile's `check` target enforces that ceiling with readelf.
* Files: `codeselect.c` (loop, CLI, layout, menu state, countdown, sounds,
  the confirm wait, choice/last files), `gfx.c` (software RGBA canvas,
  rounded frames, stb_truetype text with a glyph cache, RGBA blits,
  dirty-rect tracking + a packed sub-rect, 180-degree rotation, P6 PPM),
  `egl_stern.c` (Stern's EGL bring-up, sub-rect uploads), `art.c` (PNG +
  animated GIF through the vendored stb_image, box-downscaled into the art
  panel; a GIF is decoded ON DEMAND in the pinned/snapshot modes - one frame
  per tick - and ONCE, onto a RAM cache filled by a thread at nice 10, in
  the live menu (2.8: 13 ms a frame on the machine, more than half the CPU
  for two clips when it ran on the menu's thread; the hardware input scan is
  its own thread at nice -5 for the same reason), frame 0 kept as
  the still, the count and delays from a walk of the block stream - so a
  150-frame loop costs two panels of RAM and the menu is up after one
  frame), `audio.c` (WAV loader, 4-voice mixer) +
  `audio_fifo.c` (the rig's FIFO) + `audio_alsa.c` (the card's libasound,
  hand prototypes), `input.c` + `input_hw.c` + `input_padsw.c` (buttons),
  `conf.c` (images.conf v2), `log.c`; `select.sh`, `images.conf.example`,
  `fakebus.py`, `test/` (with `mkmedia.py`, the PIL-free test media).
* Draws into a software canvas sized from `fbGetDisplayGeometry` (1360x768
  on the bridge and the TMNT LCD) and presents it as ONE full-screen RGBA8
  textured quad: boot_display's exact EGL order and attribute lists,
  `#version 300 es` sprite shaders, VAO + VBO only, `glTexImage2D` once and
  `glTexSubImage2D` of only the DIRTY rectangle (tightly packed, w*4-byte
  rows) when something changed - an animation tick costs one panel, ~370 KB,
  not the 4.18 MB canvas - LINEAR/CLAMP set
  explicitly, never `glPixelStorei`, a swap every frame, the bring-up
  retried 6 x 500 ms (boot_display may still hold the LCD), teardown that
  leaves default GL state then `eglMakeCurrent(dpy,0,0,0)` / `eglTerminate` /
  `eglReleaseThread`. Proven against the bridge libs on a private ring
  (attach, TEXIMAGE 1360x768, per-change TEXSUBIMAGE, 124 acked swaps at
  ~61 fps, exit 0); not yet run on Vivante.
* The menu: `SELECT GAME CODE` (or images.conf's own `heading=`), one card
  per image with an `IMAGE n` label,
  the title (shrunk to fit, wrapped to two lines when it must) and the
  subtitle (wrapped to four), the highlighted card framed amber on a lighter
  fill, a footer `LEFT / RIGHT FLIPPER: choose   START or ACTION: boot` and
  `starting <title> in N s` (or `press START or ACTION to boot <title>` with
  timeout 0) — both drop the ACTION half wherever no Action button resolved,
  and the log line quotes whichever was drawn. Every line shrinks to fit and
  is then ellipsised: `gfx_fit_px()` floors at its minimum size and returns
  it whether or not the text fits, so a 199-character title (the conf's
  limit) used to run off both edges of the glass. 2-4
  images sit in a row (width scaled); 5-16 become a carousel of three cards
  with the highlighted one in the middle, its neighbours beside it
  (wrap-around), the neighbours-but-one peeking in from the edges and a
  `<  n / N  >` line under the cards. When any image has art or an
  animation every card gets a picture panel across its top - the widest
  16:9 the card allows, capped so the text block fits, the text centred
  in what is left (the picture
  aspect-fitted and centred, never upscaled; or, when its file is named
  `-full`, covering the whole card with the label drawn over it, PAD-2788:
  the choice rides on the NAME, so no conf field, manifest key or builder had
  to learn it) above the label, and the text
  packs below; with no media the picture is the v1 layout byte for byte.
  EVERY card's GIF plays on the file's own frame delays, all the time
  (David: "all boot selections should play video at the same time"); a
  card without one shows its still. A full redraw happens only on a
  state change; an animation tick repaints the panels that moved, and only the dirty
  rectangle is uploaded. A key press restarts the countdown. On confirm one
  `LOADING <title>...` frame (with the card's picture) stays up while the
  confirm sound plays to completion (cap 8 s), the sound device is drained
  and closed, and only then the choice is written and the program exits.
* Sound: `sound_move` on every LEFT/RIGHT/-/+ edge, the highlighted card's
  `music` looping (hard switch on a highlight change), and on START/Select
  the CHOSEN CARD'S own `<confirm>` when it named one that loaded, else the
  menu-wide `sound_confirm` (David, 2026-09-02: "the 'confirm sound' we
  should be able to customize for each entry if we want to"). Each card's
  clip is loaded at startup beside its music, by the same WAV rules and
  through the same by-name cache, so a file two cards share is decoded once;
  one that is missing or refused is logged and that card falls back to
  `sound_confirm`. The log names which sound played and how long the exit
  waited for it. One single-threaded s16 44100 Hz stereo mixer (4 voices,
  saturating, `volume=` gain) pumped from the main loop into ONE sink:
  `--audio auto` = ALSA when `snd_pcm_open` succeeds on `default` (the
  machine's asound.conf: dmix on both the backbox and the cabinet card),
  `cabinet_and_backbox`, `sysdefault:CARD=sgtl5000main` or `plughw:0,0`, in
  that order (`snd_pcm_set_params` S16_LE / interleaved / 2 ch / 44100 /
  500 ms, non-blocking `writei` in 1764-frame chunks, `snd_pcm_recover` on
  -EPIPE, drain + close before the choice file; **once the device is
  configured, both SGTL5000s get the game's own 50-register power-up over
  `/dev/i2c-1` (codec.c: line-out, VAG, DAC powered, analog mutes cleared -
  the kernel routes only the headphone jack and never powers LINE_OUT,
  which is what the amplifiers hang off; the reason a perfectly streamed
  menu was silent on the machine) and are put back at close**; the kernel's
  `Line Out Mute` switch on ctl `backbox` + `cabinet` is set ON as well and
  back OFF at close where it was OFF; the volume untouched unless `mixer_volume=` (or
  `volume=machine`, the machine's own number) asks for the game's codec
  curve on `backbox` + `cabinet`), else the rig's FIFO when `PAD_AUDIO_PLAY` is set
  (`44100 2` into the fmt file first, `O_WRONLY|O_NONBLOCK` with ENXIO
  retries, 200 ms lead, silence while idle, EAGAIN dropped and counted,
  EPIPE reopened through the same retries with the fmt file re-asserted
  whenever it has been removed and a 3 s gap logged once, SIGPIPE
  ignored), else none. Every failure is logged and the menu runs silent.
* Input backends (`--input`), a shared two-sample debouncer, press edges
  only, Service Back ignored (autoattract.sh presses it in the rig):
  * `hw` (default): the game's own tty setup on `/dev/ttymxc1` (460800 8N2,
    ASYNC_LOW_LATENCY, VMIN 0/VTIME 3, RTS pulse), the unaddressed bring-up
    + enumeration + `fe` identity reads (`--preamble min`; `full` also
    replays the byte-exact write-only frames captured before the game's
    first 0x11), then `88 02 11 65 0c` / `81 02 11 6c 0c` every 25 ms with
    per-node back-off when a board is silent; the node-0 cabinet word over
    `/dev/spidev1.0` (100 kHz mode 3, 8 bytes every 10 ms) for Service
    Select/Plus/Minus. The node-1 reply carries two buttons: START at bit 11
    (byte 1 bit 3) and the lockdown-bar ACTION button at bit 2 (byte 0 bit 2),
    so ACTION costs no extra bus traffic. Every ioctl failure is tolerated and
    the first 40 exchanges are hex-logged. Tested against `fakebus.py` on a
    pty (which can now press `action` as well as `left`/`right`/`start`).
  * `padsw`: the rig's keyboard file (`PAD_SW_SHM`, 4096 bytes, `held[]` at
    8 / `scr_held[]` at 280) re-read every 20 ms, ids from
    `/dump/tables/$PAD_GAME/switch_list.txt` by wire position — the same
    resolution padglhost's `cab_wire` table does, and for the same reason: an
    id is a table index that drifts per generation and the names drift too
    (17 of the 31 title lists on this disk say `LOCKDOWN BUTTON`, two of
    those with an `(OPTIONAL)` suffix; 12 say `Action Button`; metallica_spike
    names nothing at all). ACTION also has a whole-name fallback for a list that
    puts it off (1,2) — whole-name because `START BUTTON` as a substring
    would also match the `TOURNAMENT START BUTTON` that 26 of those lists
    carry. Platform ids (36 START / 25-28 service) stand before a title has a
    table; a parsed list that knows neither the wire nor a name leaves ACTION
    unset rather than aiming an id at some other switch (on beatles, the one
    list with no lockdown row, id 34 IS the START button).

    ALL EIGHT BUTTONS ARE ALSO READ BY NAME (2026-09-19), table-free: padsw.h's
    `cab[]` (padglhost, from the keyboard) and `scr_cab[]` (swkeys.py, for the
    virtual playfield's keyboard), offsets 1068 / 1076, one byte per button in
    `KEY_OF()` order, ORed into each key's sample. The menu runs BEFORE the game
    whose run builds the title's list, so on a first start it had no id for the
    flippers or ACTION and padglhost held the arrows back (item 49); the log
    said it - no `key:` in 30 s, then `countdown expired`. The bytes change
    what can FIRE, never what the footer promises (`present[]` still follows
    the list), and nothing in the game path reads them. Honesty rule, ACTION
    only: a RESOLVED list without a lockdown row still means "no such button".

    ACTION has NO platform id, deliberately. Across the 31 cached lists id 34
    is `COIN DOOR INTERLOCK` (node 0 bit 23) on seven — aerosmith_le,
    avengers_infinity_le, foo_fighters_le, guardians_le, iron_maiden_le,
    mando_le, rush_le — and a shut coin door holds that switch made, so a
    table-less menu read it as an ACTION press and confirmed itself untouched.
    The window is emulator-only: the `hw` backend reads the wire and never
    sees an id. The other platform ids were swept too: none of them lands on a
    switch anything holds made except 36 on batman, which is the same
    interlock. 36 is kept deliberately (2026-09-02) — keeping it risks one
    wrong boot on one title in an emulator-only window, a restart; dropping it
    takes the only confirm key a table-less menu has away from the other 30,
    since the flippers are unresolved there by definition. The window is
    shrunk instead: with no table the list is re-checked every 250 ms, and
    every title David runs carries a cached table. A resolved list is
    re-read whenever its mtime moves, the way padglhost re-resolves its own
    binds, because mktables repairs a partly-derived list a minute into a run.
    Tested with a scripted padsw file, the phantom case with a positive
    control on id 36, five synthetic tables and a list that changes on disk.
  * `none`: countdown only (tests).
* `images.conf` v2: lines of
  `image=<device>|<title>|<subtitle>|<art>|<anim>|<music>|<confirm>`
  (index = order; fields 4-7 optional, field 7 = that card's own confirm
  sound; up to 16), `default=`, `timeout=` (0 = wait), `font=`, `media=`,
  `sound_move=`, `sound_confirm=`,
  `volume=`, `mixer_volume=`; `--media DIR` overrides `media=`; `--out` gets
  `<index>\n`, `--last` (`/data/codeselect.last`) is read for the initial
  highlight and written on confirm. Exit 0 = a choice was written, 2 =
  anything else. Media: PNG art (pre-scaled by the tools), animated GIF
  <= 512x288 / <= 150 frames (5 s at 30 fps; ANIM_MAX_FRAMES, which must
  agree with selectmedia.py's GIF_MAX_FRAMES) / <= 10 MB (delays from the
  file, 100 ms where it says 0, clamped 20 ms-10 s), WAV RIFF PCM 16-bit
  44100 Hz 1-2 ch; a missing or
  unusable file is logged (`art: cannot load ...`, `audio: ...: unsupported
  (...)`) and skipped. Log lines: `media: N art, M anim (F frames), K
  music, C card confirm, move=y|n confirm=y|n`, `confirm: image N sound
  <file> | menu sound <file> | no sound, <ms> ms under the LOADING frame`,
  `audio: alsa <dev> ok` | `audio: fifo <path> open` |
  `audio: none (<reason>)`, and at exit `audio: <frames>
  frames written, <dropped> dropped`. `--headless` renders pin every
  animation with `--anim-frame N`; `--audio-dump FILE` captures the mix.
* Honors `-invert` in `/games/data/boot_display_cmd` (parsed exactly as
  boot_display parses it) by rotating the presented pixels 180 degrees;
  `--invert`/`--no-invert` force it.
* `--headless FILE.ppm` renders without EGL and writes the last menu frame
  (plus `FILE.loading.ppm`): the offline test, and the screenshots.
* `--snapshot FILE.ppm [--highlight N] [--anim-frame N]` renders ONE menu
  frame the way the machine shows it the moment the menu appears - the card
  asked for (else the conf default; the last-choice file is never read)
  highlighted, its GIF at frame N, the other cards their still or frame 0,
  the countdown at its full value, no rotation - as a P6 PPM and exits 0
  with nothing else started: no display, input, audio, choice or last
  file. The Multi-boot tab's preview runs it under `qemu-arm-static -L`
  against the rootfs copy to play the highlighted card's animation; stdout
  says `frame F of N`. Under qemu an absolute
  font/media path is looked up in the `-L` sysroot first, then on the host
  (README.md, "Paths under qemu").
* `--frames K` writes a WHOLE RUN of K frames - `--anim-frame`, then the
  next, wrapping - out of that one load, because the preview otherwise pays a
  process start and a re-decode of every PNG, GIF and font per frame to move
  one panel: 16 frames measured 1313-1346 ms as 16 runs against 228-243 ms as
  one, same bytes out. K > 1 makes the `--snapshot` value a printf pattern
  taking exactly one bare `%d`, the frame number, so the caller keeps its own
  file naming; anything else is refused before a byte is written. K = 1 (the
  default) is the single-frame path untouched. A K past the animation's
  length, or any K on a card with no animation, is trimmed rather than
  writing the same file twice, and the trim is logged.
* `select.sh` is the hardware hook: after `/etc/init.d/game`'s own
  `pkill boot_display ` it waits up to 3 s for boot_display to be gone, runs
  the selector, reads the index and looks the device up in images.conf
  (busybox awk: split on `|`, then the device on `:`). Index 0 touches
  nothing (the primary is fstab's mount). Otherwise `umount /games`, then
  `<dev>` = `mount -t ext4 -o ro,relatime,exec <dev> /games`, and
  `<dev>:<sub>` = `mkdir -p /mnt/multi` (falling back to
  `/var/volatile/multi` on the read-only rootfs) + `mount -t ext4 -o
  ro,relatime,exec <dev> /mnt/multi` + `mount --bind /mnt/multi/<sub>
  /games`; the new `/games` must have `game`. Any failure undoes the mounts
  and puts `/dev/mmcblk0p3` back on `/games`: the primary boots. It never
  touches `/mnt/boot`; it passes `--log` (and writes its own lines) only when
  images.conf has a `log=` line (`--debug-log`), else the card gets no log at
  all; the `CODESELECT_*` variables let `test/select_sh_test.sh` run the whole
  hook against a fake selector and fake mount/umount (`CODESELECT_LOG` forces
  the log on or, empty, off).

## Card builder

`mkmulticard.py` (run under WSL): takes the primary image and N extra images,
writes the layout above onto a sparse output file, injects the selector into
p2 with `debugfs -w`, verifies every copied range by digest and every ext4
by `e2fsck -fn`, and prints the `images.conf` it wrote. `--verify` re-checks
an existing output.

## Updating a card in place (item 93)

The card records what is on every games tree - `trees.json` on p2 beside `build.json`
(format 1: per image the device, the subdirectory, the source's stamp, every file's
sha256/size/mode/owner, every symlink and directory, the bypass's own digests for the game
and the .sidx; the primary's identity for the update gate; which partitions were written
in place; a DIRTY list while an update runs) - and `mkmulticard.py update` changes only
what changed: stamps against the record, a diff per tree, a loop mount per touched
partition (root; `--direct-io=on`), tmp + rename writes with adds before removals, the
bypass through the mount, the record written last.  The engine is
`tools/spike2_emu/treesync.py` (pure Python, tested on Windows); the mount, the lock, the
p2 primitive and the CLI are mkmulticard's.  A partition written in place is held by
`verify` to the record, never to a range md5: a rw mount alone stamps the superblock.
Metadata is never identity - two cards were found with files equal in path, size and
mtime and different in content.  The multi layout's p7 grows on demand up to the Stern
size class.  Full detail in `tools/spike2_emu/README.md`, "Updating a card in place".

## The compact layout (item 95) - opt-in, default off

A third layout, `store`, chosen only by `--layout store` (the app's tick, off by default):
the primary's own p3 grown with `resize2fs` on the loop device, the extras inside it as
`img1/`, `img2/` ... beside the primary's tree, and one `.blobs/<sha256>.<mode>.<uid>.<gid>`
store every regular file of every tree is a hardlink into - one inode per unique (content,
mode, owner).  The primary is adopted by linking (its inode numbers stay the source's; zero
bytes rewritten); each extra writes only the blobs the store lacks.  p5/p6 are re-laid after
p3; no p7.  Device form `/dev/mmcblk0p3:img1`: `select.sh`'s `<dev>:<sub>` branch handles it
unchanged (umount /games, mount p3 at /mnt/multi, bind the subtree).  David's three TMNT
images: 18 GB -> about 8 GB.  `update` converges the store (a held blob is linked, never
written; orphans collected); `verify` holds the store to its invariants (names, attrs, link
counts = 1 + references, every file a link, no orphan/tmp, full: every blob hashes to its
name).  The bypass runs through the mount and the patched game is adopted under its own key.
Never USB-update a store card (a Stern update writes through shared blobs); `bypass` refuses
one.  Hardware-only proofs, until which the tick says experimental: Stern's update/spk layer
tolerating `.blobs/` and `img1/` at `/games`' root, and the same-device remount.  Detail in
`tools/spike2_emu/README.md`, "The compact layout".

## Image groups - one card that rolls a member every power-up (item 106)

A tester wanted twenty to forty song-set variants of one title on a single card, one of
them chosen at random on every power-up, sitting in the menu beside Stern's build and his
own: "for the end user, everything looks standard except for the songs".  A group is that
card.

**Grammar.** Members stay ordinary `image=` lines; ONE new key names them and carries a
card's display fields exactly as an image line does:

```
group=<members>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]
```

`<members>` is 0-based image indexes as a range and/or a list (`3-5`, `3,5,7-9`).  The
builder writes the line immediately before its first member and the card sits in the menu
where the line sits.  **`select.sh` is untouched**: its awk counts `image=` lines and the
choice file still holds an image index, which is the whole reason members are image lines
rather than a line kind of their own.

**Images and cards are now different numbers.** `CONF_MAX_IMAGES` is 64 (the trees on the
card), `CONF_MAX_CARDS` 16 (what the menu draws and the player scrolls), `CONF_MAX_GROUPS`
8.  A group of forty variants is forty images and one card.  Everything visual in
`codeselect.c` - the media arrays, the layout, the carousel, the `< n / N >` counter, the
snapshot, the animation tick - walks CARDS through `conf_card_face()`; only the boot
decision and the two index files still speak in images.

**Highlight and memory.** `default=`, `--default`, `--highlight` and `/data/codeselect.last`
stay IMAGE indexes, and an index that is a member highlights its group's card.  That one
mapping is why a group needs no state file: the remembered member lights the jukebox card
up again and the next countdown rolls from it afresh.

**The roll** happens at the confirm, not at start-up, so the time the player spent reading
the menu is in it.  The member `/data/codeselect.last` names is excluded, so a group of two
or more never repeats across two power-ups - a fair coin over three sets would repeat about
a third of the time, which is the complaint that filed this.  The seed stirs four sources
because not one is good alone on this machine: `/dev/urandom` (the card's 3.14 kernel, asked
best-effort), `CLOCK_MONOTONIC` (only nanoseconds since power-up, and a cold boot reaches
this menu at very nearly the same one every time), `time()` (one value for a whole run) and
the pid (nearly constant in an init that starts the same processes in the same order).
`--pick <image>` and `--seed N` are for tests and proof runs and are never written to a
card; a `--pick` that is not a member of the confirmed card is refused and the roll happens
anyway, because the menu must never boot something it did not offer.

**Nothing about a group is fatal.**  A member naming no image line is dropped, a group left
with no member is dropped, an image named by two groups belongs to the first, image 0 is
never a member (the primary must stay bootable on its own), and a one-member group behaves
as a plain card.  Each is logged as a `conf:` line and the machine boots.  Only the limits
refuse a file, exactly as too many image lines always has.

**Compatibility.** A new selector reads an old conf unchanged, and a conf with no `group=`
line produces byte-identical log and snapshot output - the `card K/M` clause appears only
where groups exist.  An old selector (2.9 or below) ignores `group=` and refuses more than
16 image lines, so it exits 2 and the primary boots: degraded, not bricked.  `inject` gates
on the selector reading 3.0 or above.

**A trap for the HEADLESS HARNESS ALONE, and narrower than it first looked.**  Under a bare
`qemu-arm-static -L $ROOT` the open of `/dev/urandom` is redirected into the rootfs copy, where
`dev/urandom` is an empty regular file, so the read returns 0 bytes and the clock seeds the
roll; the log says so on the line `group: /dev/urandom gave 0 byte(s)`.  That is the
headless tests' harness and nothing else.  **A real rig run chroots into the rootfs, where
`/dev/urandom` is the device node, and the seed line reads `urandom+clock`** - measured on the
2026-09-10 proof run below.  On the machine it is the real character device too.  The fallback
exists for the case where the card's 3.14 kernel does not answer, not because this path is
normally starved.

**PROVEN IN THE EMULATOR, 2026-09-10.**  David's TMNT store card
(`turtles-1_59_0.store-stock+1987pro+1987le.16G.sdcard.raw`, the one he flashed and booted on
the machine for item 95's gate) had its MENU alone re-injected: the stock build as image 0, and
the 1987 pro and the 1987 LE as one card called `1987 RANDOM`.  Three image lines, two cards.
`default=1` names a MEMBER, so the countdown lands on the group and every boot below is an
UNATTENDED POWER-UP with no key press at all - the tester's actual case, and a stricter test
than pressing START on the card.

| boot | last choice | the menu said | it booted | rendering |
|---|---|---|---|---|
| 1 | 0 (left from the machine) | `highlight 0 (STERN 1.59.0) from last choice, card 1/2` | `chose 0` - no rolled clause, because a plain card does not roll | stock |
| 2 | none | `highlight 1 (1987 RANDOM) from conf default, card 2/2 (group 1987 RANDOM, 2 members)` | `group: card 2 boots image 1 (rolled from 1987 RANDOM: 2 candidates, urandom+clock)`, `p3:img1` bound | 51 fps |
| 3 | 1 | `highlight 1 (1987 RANDOM) from last choice, card 2/2 (...)` | `group: card 2 boots image 2 (rolled from 1987 RANDOM: 1 candidate)`, `p3:img2` bound | 45 fps |

What each row is for.  **Boot 1** is the control: a plain card in the same menu still behaves
exactly as it did, and its `chose` line is unchanged.  **Boot 2** is the roll itself - the seed
came from `urandom+clock`, and `run_game.sh` reported `1 group line(s) carried from the card`,
so the emulator's index gate agreed the card's image count matched what it resolved.  **Boot 3
is the property the whole item exists for**: the remembered member re-highlighted its GROUP's
card (which is why a group needs no state file of its own), and the roll then excluded it,
leaving `1 candidate` - so the card played the other build.  Two consecutive unattended
power-ups, two different games.

**Hardware proof is David's**: the same card, two power-ups of his machine.  The card is left as
a group card for exactly that; its previous three-image menu was saved first and can be injected
back.

## The SETTINGS tile: color correction on the machine (PAD-307)

David, 2026-10-01: "someone would not like the color correction that we've applied or want to
slightly tweak it on the machine ... a settings tile at the end of the multi-boot menu ... one of
the items would be color correction and in that they could navigate around and change the values
and see how they are affected on the screen itself" - and then, "each game image can have its own
color profile", "or optionally a 'set to all'".  Later the same day: "the settings section can be
optional when setting up the multi-boot menu. and it should have a default 'menu gear' icon on it".

**Optional, and on by default.**  Menu settings in the Multi-boot tab has the tick "End the menu
with a SETTINGS card" (Stern only; `settings_tile` in the form, `--settings on|off` to
mkmulticard, `settings=` in images.conf, recorded in build.json and read back from a card).
Unticked, the menu never shows the card, whatever the images carry.

**What the operator sees.**  The last card is SETTINGS whenever an image's game can be adjusted.
Its picture is a menu gear the selector draws itself (`gfx_gear`: eight teeth, anti-aliased, in
the card's title colour, so no file rides on the card): in the picture panel when the menu has
artwork, above the words when it does not.  START on it opens a list - COLOR CORRECTION, BACK TO THE GAMES -
and Color correction shows, per game, the Color profile tab's own controls: START FROM (As built,
Recommended, No change, Black and white), BRIGHTNESS, CONTRAST and SATURATION (PAD-537: the plain
controls an owner reaches for; saturation is the tab's "Color strength"), MIDDLE SHADES and COLOR
LEVEL for red, green and blue, DARKEST SHADES; then SAVE FOR THIS GAME, SAVE FOR EVERY GAME (two or more
adjustable images) and BACK / LEAVE WITHOUT SAVING.  A GAME row picks which image is being set.
The right half is the tab's test card, corrected on the CPU with the same maths the shaders run,
so a press moves the picture.  Flippers (or Service -/+) move between rows; START / ACTION (or
Select) changes a row, and while changing, the flippers step the value - held, they repeat.

**What is never in the way.**  No countdown runs inside Settings; on the tile itself the countdown
boots the card the menu opened on (the tile boots nothing); two minutes with no press closes
Settings without saving (`PAD_SETTINGS_IDLE_MS` for the tests).  An unattended machine always
ends up playing.

**Where the numbers live.**  The game's colours are literals in its drawing shaders (PAD-305,
`shader_profile.py`), so a build now always writes `pad_cp` in ONE shape (`TUNABLE_TEMPLATE`, held
to colour.c's copy by a test): every term present and every number `%.6f` of a value in [0, 10),
eight characters.  `mkmulticard` reads each tree's game program (`tree_colour`) and writes the
numbers it was built with as `color_profile=<image>|<gamma>|<gain>|<lift>|<saturation>|<name>`;
that line is what makes an image adjustable and what "As built" puts back.  Saved numbers go to
`/data/codeselect.color`, one `<device>|...` line per image (a line equal to the build's is
removed rather than written).  BRIGHTNESS and CONTRAST have no shader slot of their own: a line
carries them as a fifth field (`|<brightness> <contrast>`, only when either is not 1) so the menu
shows them again, and the apply step and the test card fold them into gain and gamma the way the
Color profile tab's `Profile.curve()` does (`colour_folded`; settings_test holds the two together).  A v1.60 build (its `pad_cp` leaves out terms it did not need) has
no slot to write into and gets no line.

**How they reach the game.**  `select.sh` (`own_color`, after the image is mounted and its scores
and modes are bound) asks the selector: `codeselect --apply-color --image N --program
/games/<title>/game --to /var/volatile/padcolor/<title>.game`.  It copies the program into RAM
(the exec-capable tmpfs), rewrites every `pad_cp` slot in place (all or nothing: every definition
must match the template), and the copy is bound over `<title>/game`.  Exit 1 = nothing to do,
anything else = refused; either way the program the image was built with runs.  The games
partition is never written, so the store's blobs, `trees.json`, the bypass record and `update`
are untouched.  A program needs RAM for its copy (6-9 MB for most titles, 62-190 MB for four);
less than its size + 96 MB free and the step refuses.  The rig does the same step after its bind
(`run_game.sh`), with the card's `color_profile=` lines carried on the group lines' image-count
gate.

**Proven in the emulator, 2026-10-01** (rig slot 1, hidden and muted).  Card: `mkmulticard build
--layout store` of stock `turtles_pro-1_59_0.Release` plus the same card with a Try it override
set whose only change is the Recommended profile (9 of 10 shaders, the adjustable shape); the
builder wrote `color_profile=1|1.1000 1.2000 1.3500|...|0.9000|Recommended`.  Run 1: the menu
showed STERN STOCK, TMNT RECOMMENDED, SETTINGS; Settings > Color correction opened on image 1
"As built"; START FROM stepped to Black and white with the test card going grey as it moved;
SAVE wrote `p3:img1|1.0 1.0 1.0|1.0 1.0 1.0|0 0 0|0.0` to the rig's `/data`; back to the games,
image 1 booted: `color: image 1 ... 9 color function(s) rewritten in a 6467584-byte copy`, `bound
over /games/turtles_pro/game`, and the game's attract came up in greys (glshot), no validation
error.  Run 2 (a power-up later): Color correction remembered Black and white; START FROM back to
As built and SAVE removed the line; image 1 booted with `nothing set on this machine: as built`,
no copy, no bind, attract in colour.  Teardown `alive.sh` 0 after each.  The emulator proof is the
verification: David is not running it on the machine.

## Editions, no menu: the game's EDITION setting picks (PAD-495)

A tester keeps a Standard and a 70th Anniversary look of one Godzilla card and asked for "a
feature that allows mass change of color profiles, scene settings and small assets ... selected
in the service menu", then for "a separate bank of videos/images/scene assets" the setting pulls
from.  The bank is this card: every image is an edition of one game, in order.

**The setting.**  Each edition's Write takes over the game's DEPRECATED INSERT LED MAX BRIGHTNESS
(id 33 on Godzilla 1.16, read by nothing) as **EDITION**, values 1..n, on the Attract Mode page
beside the game's own BOOT SCREEN, with the editions' names in its help line
(`plugins/stern/menu_settings.py`, `editions.py`; PAD-494's MUSIC MODE is the same mechanism on id
31, and both share one category table).  The machine keeps the value in its settings store under
SHA1("EDITION"), as it keeps every setting, and writes a new `/data/nv/<title>/NVM` generation the
moment it is accepted.

**The boot.**  `edition=<store>|<sha1>|<n>` in images.conf (conf.c) sends `edition_boot` before
anything is drawn: the live value off the newest generation (nvm.c, the reader `volume=machine`
uses), and edition k boots image k-1.  No record (a machine that never set it), a value outside
1..n or past the image lines boots image 0, which is the game's own default too.  Nothing reads a
button and nothing is drawn; the choice and last files are written as a confirm writes them, so
select.sh and run_game.sh need nothing new.  `--snapshot` still draws the cards (the tab's
preview).  A line this cannot read is warned about and the menu comes up.

**What the card builder refuses** (`mkmulticard.py --editions`, `edition_for_plan`): an image whose
game program does not carry EDITION, carries it for another count, names the editions otherwise,
is another title or version, or captions any setting differently - every edition shares one
settings store, and a store meeting a different table is what PAD-148 suspects of resetting a
machine.  For the same reason no group and no `scores=` line on such a card.  The selector must be
3.2 or later (`SELECTOR_EDITION_VERSION`): an older one ignores the key and shows its menu.

**Proven in the emulator, 2026-10-10** (rig slot 1, hidden and muted; card built by `mkmulticard
build --editions` from a Write-built Standard card and the stock card plus a 70th Anniversary
edits folder carrying the Black and white profile).  Boot 1, a store with no EDITION record:
`edition: no EDITION setting read (...); edition 1 boots`, attract in colour.  EDITION set to 2 in
Adjustments > Machine Settings > Attract Mode: generation 00000012 holds 2.  Boot 2: `the
machine's EDITION is 2 of 2`, `[select] chose 1 70TH ANNIVERSARY`, attract and the service menu in
greys, the menu showing Edition 2.  Set back to 1, boot 3 chose image 0 and the colours came back.
Frames and logs in the ticket's artifacts (`work/artifacts/PAD-495/emulator`).  Not run on a
machine.

**Round 2, the same day, the whole user flow on both models.**  Premium/LE and Pro 1.16, each
edition a whole Write-built card carrying MUSIC MODE (PAD-494) and EDITION in one program, put on a
card by the Multi-boot tab's own `build_args` (Compact build + the tick): image 1 cost 2 files, and
its music-modes runtime went to `modes/img1`.  EDITION 2 -> the next power-up chose image 1, drew it
in greys, and image 1's runtime played mode 2 from the MUSIC MODE the other edition had set (one
store).  Apply to card with the tick off (`--no-editions`) brought the menu back, highlighting the
image the editions boot had remembered; on again, the card booted by EDITION.

## Back to the menu without a power cycle (PAD-1309)

A tester: "a way to call up the multi-boot menu without having to turn the machine off and
then back on".  **Hold BACK on the coin door for 3 s during a game** (Menu settings: Hold BACK, the card's `back_hold=`; 0 = off) and the machine restarts
into the menu, as at power-up.

**How the game's own button is seen.**  `padmenu.so` (padmenu.c) is preloaded into THE GAME by
the multi-boot form of the game_monitor hook (`modehook.MENU_HOOK_LINES`: padmenu.so and the
booted image's mode.so, each when it is there; `mkmulticard.ensure_menu_hook` on every inject).
It passes every call through.  It remembers the fd the game opens for the cabinet chain,
`/dev/spidev1.0` (any fd: the rig's shim answers with a stand-in), and after each of the game's
own 8-byte SPI_IOC_MESSAGE transfers on it reads rx[1] bit 3, Service Back, active low - the
hardware, so the same on every title and version.  It never sends a byte (the tx half drives
the amplifier enable).  Only that device counts: another SPI device's bytes read as BACK would
restart a machine nobody asked to.  An unbroken hold runs `select.sh --reboot` (`sync;
reboot`) once, detached, with no LD_PRELOAD.  A 2 s press (autoattract's, a tech's tap) does
nothing.

**Spike 3** (`-DPADMENU_S3`, `make PLATFORM=s3`): BACK is rx[0] bit 3 of `/dev/spidev4.0`.
padselect_s3.sh copies padmenu.so to /tmp before the bind over /games hides /games/pad, and
puts it first in the game's LD_PRELOAD (a mode hook appends after it); the restart is `sync;
reboot` itself.  A game restarted by game_monitor after a crash runs without it until the next
boot.

**In the emulators** a real reboot is never right (the guest runs as root on the PC's Linux):
each rig passes `CODESELECT_REBOOT`, and padmenu.so does nothing when it sees a rig's
variables without one.  Spike 2: `run_game.sh` preloads it on menu runs and the restart is
`dump/reboot.req` (+ `dump/padmenu.restart`, kept), which watch.sh boots from the menu.  Spike
3: `s3run.sh` leaves `connectivity/dump/padmenu.restart`; `PAD_S3_MENU_SO` tries the object on
any card.

**Proven in the emulator, 2026-11-14.**  Spike 2: a two-image Godzilla LE 1.16 card built by
mkmulticard (game_monitor hooked), booted with the menu; in attract a 2 s BACK did nothing; a
6.5 s hold from 20:46:44 -> padmenu asked at 20:46:49.56 -> watch.sh restarted -> the menu came
up again -> it booted again.  Spike 3: Fallout LE 0.82 with padmenu.so in front of the rig's
shims; a 2 s BACK nothing; a 6.5 s hold -> the restart asked 6.1 s in, `padmenu: BACK held` in
the game's stderr.  `test/padmenu_test.sh` (none / hold / pulse / another device / a rig with no
stand-in), `select_sh_test.sh --reboot`, `padselect_s3_test.sh`, mkmulticard selftest part 9b.

### The other makers (PAD-1309, run 2)

* **Barrels of Fun** (`make PLATFORM=bof`, `-DPADMENU_FAST`): the game's FAST Neuron port
  (`/dev/ttyACM*`) pushes `-L:05` / `/L:05` when EXIT (switch 5 on every title) changes;
  padmenu.so passes `read()` / `__read_chk()` through and reads those lines, and a thread of its
  own times the hold (lines come only on a change).  The update's `.bash_profile` hook exports
  LD_PRELOAD for the loop that starts the game.  `sync; sudo -n reboot`.  x86-64, dlsym and
  pthread pinned to GLIBC_2.2.5: it asks for 2.17 at most.
* **Spooky** (the same object, `make PLATFORM=spk`): padselect_spk.sh starts the game with it,
  `PADMENU_PROTO=warden|pinotaur` and `PADMENU_SWITCH` from spk.conf's `B=` (94 / 63).  The
  boards' binary stream is followed a message at a time by opcode size, so a byte inside a
  coil config or an LED row is never read as BACK.
* **Spooky's P-ROC titles** (Rick and Morty, Alice Cooper): Python 2.7 procgame games, and the
  rig runs a pure-Python pinproc, so the hook is Python (`padmenu_proc.py`, the game's
  sitecustomize via PYTHONPATH): it wraps `pinproc.PinPROC` and asks the game's own `exit`
  Switch `is_active()` on each `get_events()`.
* **The Big Lebowski** already has a way back: Version Select in its service menu restarts the
  game into the menu.
* **Jersey Jack** (PAD-1318): the game is Sentinel-wrapped (no LD_PRELOAD), and `/dev/jjpio100`
  pairs every read with an OUT frame the game drives at 1 kHz, so a second reader on it is not
  safe, and its service menu has no reboot item; the way back comes through the game's own
  exits.  The game exits 254 when Escape is pressed on a USB keyboard (rungame.sh's own
  `254) # pressed escape` case, which stock leaves empty, so the loop starts the game again).
  mkjjpmulti's third rungame.sh patch puts `padselect.sh --menu-reboot` first in that case: with
  a multi-boot conf it drops the maintenance mark (the menu must show), syncs and reboots;
  without one it returns and the stock loop goes on.  `strip_hook` takes the line back out.
  Proven on the real Guns N' Roses 3.03 rungame.sh in a private overlay of the image, with a
  stand-in game exiting 254 and a stand-in `reboot`: stock restarted the game 13,217 times in
  6 s and never rebooted; patched, each boot went menu, game, 254, reboot, and the next boot
  showed the menu again.  And on the real game, 2026-11-15, in the JJP rig with the Sentinel
  key (hidden, muted): from attract, Guns N' Roses 3.03 exited 254 within a second of an Escape
  press, in two runs (a 500 ms hold, then a single 150 ms press on a fresh game).  An instant XTEST tap (`xdotool key`, down and up in
  microseconds) is not seen; a human press is.  Rig catch: Sentinel calls any `DISPLAY` above
  `:1` a remote session and stops with "Terminal services detected (H0027)", so a hidden JJP
  run needs its Xephyr on `:1` (`:0` is WSLg), not a high display number.

Proven on the real games in each rig: Dune (BoF), Looney Tunes (Warden), Halloween (Pinotaur),
Rick and Morty and Alice Cooper (P-ROC): a 2 s press did nothing, a 6.5 s hold asked for the
restart 5.1-5.8 s in.  Tests: `test/padmenu_fast_test.sh`, `tests/test_padmenu_proc.py`,
`padselect_spk_test.sh` 9, `padselect_proc_test.sh` 9/9b, `test_mkbofmulti` (the profile).

## What is deliberately NOT in the proof of concept

* Per-image NVRAM snapshots (settings/scores kept apart per image). Both
  TMNT images are 1.59.0, so the board NVRAM is shared cleanly; two different
  versions of one title may re-initialise on swap (the Beatles multi-boot
  finding). Designed for, not built.
* USB code updates while a non-primary image is selected write into that
  image's partition (the `update` script uses `/games`), which is the
  behaviour one would want; the primary's p3 is only updated when it is the
  one selected.

## Proven in the emulator (2026-09-01)

Card: `mkmulticard.py build` of `turtles_pro-1_59_0.Release` (primary) +
`TMNT 1987/turtles_pro-1_59_0.1987-upscaled` (extra) — 14,723,055,616 B,
p7 at LBA 15353856, `verify` PASS (every copied range md5-equal to its
source, every ext4 fsck-clean, p2 differs from stock by exactly the five hook
lines and `/usr/local/codeselect/`). Runs: `PAD_CARD=<that .raw>
PAD_CARD_CACHE=0 PAD_SELECT=1 PAD_AUDIO=0 watch.sh`, four times:

| run | keys (swpoke ids 64/65/36 = RIGHT/LEFT/START) | chose | result |
|---|---|---|---|
| 1 | right, left, start | 0 STERN 1.59.0 (p3, primary in place) | attract mode ~200 s after hand-off; NVRAM grades GE/CE/ZK = **P/P/P** in both slots (`nvgrades.py`); no validation banner |
| 2 | right, start | 1 TMNT 1987 (`bound over /games/turtles_pro` from p7) | attract; P/P/P; but the host video player still served the primary's clips (fixed: `dump/vidroot`) |
| 3 | right, start | 0 — the highlight had been remembered at 1, RIGHT wrapped to 0 | attract (the last-choice memory works) |
| 4 | right, start | 1 TMNT 1987 | `[padvid] clip root overridden by dump/vidroot: .../tmnt_multi.p7/turtles_pro`; attract shows the 1987 cartoon art |
| 5 (after the review fixes) | right, 95 s dwell, left, start | 1 TMNT 1987 | watch.sh no longer drops the selecting flag on a wall-clock bound (no `giving up` / `the game exited`); the 1987 splash `Back in 1987` was on the glass 1 s after START; attract at 259 s; clean teardown |
| 6 (v2: three images, media, bypass) | right, left, start | 1 TMNT 1987 from `p7:img1` (multi layout) | three cards with the cards' own logos, the 1987 animation on the highlighted card, move/confirm sounds through the rig's audio FIFO (`guest reports 44100 Hz x 2 ch`, padplay fed/played growing), confirm played 1.7 s under the LOADING frame, videos from `tmnt_multi3.p7/img1`, attract, grades P/P/P; one emulator-only gap: the FIFO reader dropped at 31 s and the menu's later sounds were lost - root-caused 2026-09-02 (reproduced standalone) to the rig's Windows padplay.py dying on its first `print()` after the wsl.exe session that launched the run exited, with playaudio.sh's restart loop blind to it (the interop stub never returns), so no reader ever came back for the game either; the selector had been retrying correctly and now names the gap and re-asserts the fmt file; the rig-side fix (a print-proof player, a restart loop that trusts the relay's "player went away" rather than the stub) is proposed, not applied |

| 7 (item 95: the STORE layout, three images inside p3) | start / right, start / right, right, start (one run per image, `PAD_CARD_CACHE=0 PAD_SELECT=1 PAD_AUDIO=0`, keys within the menu's 15 s) | 0 STERN 1.59.0 (p3, primary in place); 1 TMNT 1987 PRO (`p3:img1`, bound over /games/turtles_pro, `clip root overridden by dump/vidroot: .../sdcard.p3/img1/turtles_pro`); 2 TMNT 1987 LE (`p3:img2`, bound over /games/turtles_pro) | card `turtles-1_59_0.store-stock+1987pro+1987le.16G.sdcard.raw` (15.49 GB apparent = the 16G class exactly; 3.35 / 1.65 / 1.59 GB unique, 5.40 GB shared and stored once, 7.6 GB free; `verify` PASS in full: 1827 blobs, every tree file a link into the store, link counts exact, 6.58 GB of blobs hash to their names); the menu listed all three with the right trees, every choice landed (`[select] chose N`), the game drew its attract with each image's OWN art (image 0 the modern art, images 1 and 2 the 1987 cartoon - the framebuffer read back with `glshot.sh`), START fed a ball every time (`[ball] trough 5/6 after the feed`) and the glass showed PLAYER 1 / BALL 1 (Raphael on image 0, Donatello on image 1; the LE, on a fresh per-title NVRAM, first showed Stern's GUIDED SETUP - stepped to Save & Exit with SERVICE PLUS/SELECT (ids 26/25, 300 ms presses), a coin (39), then START - PLAYER 1 over the 1987 rooftop intro, a ball fed); no validation line; clean teardown, `alive.sh --total` 0 after each. `cardmount.sh`'s title rule had to learn that `img1/game` is a symlink (it would have run image 1 as the primary). |

| 8 (item 105: FIVE images, the carousel) | 8a: right, right, left, left, left, start / 8b: left (one press, over the wrap), start | 8a: 0 STERN STOCK (p3, primary in place) — the highlight had been remembered at 1, so five presses walked 1→2→3→2→1→0 / 8b: **4 `1987 PRO B` (`p3:img4`, bound over /games/turtles_pro)** | card `turtles_pro-1_59_0.store-5image-item105.16G.sdcard.raw` (15.49 GB = the 16G class exactly; five turtles_pro 1.59.0 trees, 3.35 + 1.65 GB unique, **13.96 GB shared and stored once**, 9.24 GB free; `--bypass-validation`, `--debug-log`, a five-image synthetic media set, `timeout=30`). `PAD_CARD=<raw> PAD_CARD_CACHE=0 PAD_SELECT=1 PAD_AUDIO=0 watch.sh`, twice. **`layout: carousel of 5 (3 visible, 389 px cards)`** — the first time the 5+ layout has run anywhere but `headless.sh`. The selector drew at 60/s (`perf: 301 loops in 5 s, longest 27 ms`), the EGL bridge at 59.9 fps. Run 8b is the WRAP: from card 1 of 5, ONE left flipper gave `menu: highlight 0 -> 4 (1987 PRO B), card 5/5 - wrap`, and the two `glshot.sh` frames show `< 1 / 5 >` with *1987 PRO B* as card 1's left neighbour and then `< 5 / 5 >` with *STERN STOCK* as card 5's right neighbour — the set is a ring, and the counter says where in it you are. START gave `[select] chose 4 p3:img4 turtles_pro - bound over /games/turtles_pro`; the game reached ATTRACT and streamed its scene video at 29.6 fps (`ch0 handed the game 60 frames in 2022 ms, late 1`), PLAYER 1 / CREDITS 1/4 on the glass. Both runs torn down with `killgame.sh`, `alive.sh` 0 after each. Hardware proof is David's: the same card on the TMNT. |

**Item 109, 2026-09-10, on the same five-image card.** The frame cache follows
the highlight now instead of being filled once in image order, so this card was
re-run to show the no-regression case: its one animated clip fits the budget
outright, and every re-aim logged `1 kept 0 new 0 dropped` — nothing freed,
nothing re-decoded, because the wanted set did not change. The clip finished
`played 104 drawn 104`, equal, so no repaint was lost to the re-aiming, and the
wrap still logged `highlight 4 -> 0, card 1/5 - wrap`. Attract reached, torn
down, `alive.sh` 0. The cases where the budget actually binds are headless and
padsw, not here: this card cannot exhaust it.

The selector attached to the live GL bridge after padglhost was already up,
drew at ~60 fps, mapped the flipper ids from the title's switch table, and
exited 0 within 30 ms of START; watch.sh rode the `dump/selecting` flag
across the hand-off and `alive.sh` read 0 after every run.

## Testing on the machine (David)

1. Flash `D:/Pinball/TMNT 1987/multi/turtles_pro-1_59_0.multi-stock+1987patched.16G.sdcard.raw`
   (stock 1.59.0 + the Insider-clean patched 1987 build) to a 16 GB card with
   the app's *Build / flash SD card…* (any card ≥ 14,723,055,616 B) or
   `dd bs=4M conv=fsync`.
2. Power up. Expect the Stern logo, then within ~2 s of where the game would
   normally start: the SELECT GAME CODE menu. Flippers move, START or the
   lockdown-bar ACTION button boots;
   15 s countdown boots the remembered image. Service **−/+/Select** on the
   coin door do the same without the node bus.
3. If the menu never appears the card boots the primary (stock) by itself —
   nothing else changes. Read the serial console, or build the card with
   `--debug-log` and pull `/dump/log/codeselect.log` (the card's p6, or
   through a root shell): look for `egl: up after N attempt(s)`,
   `nb: node 8 switches 00 ff 1f fb 40 00 00 00` (the first 0x11 answer) and
   `spi: rx ff 0f 0f …`. `short reply (timed out)` on every frame means the
   node board wanted more of the game's bring-up: rebuild the card with
   `--preamble full` in `select.sh`'s codeselect line (opt-in replay of the
   byte-exact captured frames) and send the log back.
4. Insider Connected: log in from the stock image first (it grades and
   persists P/P/P), then from the 1987 image.

## The JJP build (item 114) — the same menu on a JJP machine

`make PLATFORM=jjp` builds the SAME sources, natively on the WSL host, as
`build-jjp/jjpselect` for a JJP machine's rootfs (x86-64, Ubuntu 21.10,
glibc 2.34, Mesa, an X server that `jjp.service` starts through `xinit` for
`rungame.sh`).  Nothing in the menu, the conf, the media, the themes, the
groups or the choice contract changes; three files stand in for the Stern
hardware and one header defends the build:

- **`egl_x11.c`** implements the `egl_stern.h` interface on an X window:
  override-redirect, at 0,0, sized to the main display (a screen wider than
  16:9 — a second display — is cut to a 16:9 box of its height).  EGL/GLES2
  are **dlopen'd, never linked** — the build host has no libGLESv2 at all,
  and a machine whose Mesa is missing or broken still gets a menu through
  the second path, **XPutImage** of the canvas, centred (`PAD_SELECT_NO_EGL=1`
  forces it, for a proof run or a diagnosis; it paces itself to 60 Hz, the
  vsync a swap would give).  Xlib is declared by hand, like EGL always was;
  `Visual` and `XSetWindowAttributes` are the two structs laid out by hand.
  `w`/`h` reported to the menu are the CANVAS (1360x768), so the layout, the
  snapshot and the picture on the glass are one thing; the quad scales it.
- **`input_jjpio.c`** (`--input jjpio`) reads the cabinet buttons the way
  JJP's own installer helper does — `jjpcrt`, unstripped on every install
  stick: `read(fd, buf, 64)` then `write(fd, 64 zero bytes)` on
  `/dev/jjpio100` (udev's name; `/dev/jjpio0` is the driver's).  **LEFT =
  byte 1 bit 0, RIGHT = byte 1 bit 2, START = byte 3 bit 0, active low**,
  press = released-then-low.  The zero OUT frame is JJP's idle frame, written
  by their installer on a powered machine, so it drives no coil; it is the
  only thing ever written.  Paced to 200 Hz behind `poll()` (the rig's CUSE
  board answers at once).  A missing board is one log line and a menu that
  times out into the primary.  The front **Volume+ / Volume- buttons are
  byte 1 bits 5 and 6** (GNR's device table: `dswitch_plus` "Up / Volume+
  Button" 0x20, `dswitch_minus` "Down / Volume- Button" 0x40 - one title's
  table, not jjpcrt's) and arrive as `EV_PLUS` / `EV_MINUS`.
  `key_left=` / `key_right=` / `key_start=` / `key_plus=` / `key_minus=`
  `<byte>.<bit>` in images.conf move a button; `--learn` logs the four
  cabinet bytes whenever they change, which is how a machine is calibrated.
  No Action button, no Select/Back: `input_has()` keeps them off the
  footer.
- **The menu's sound on a JJP machine (item 120).**  JJP runs its amplifier
  chain at full and turns only the game's own stream down, so the menu's
  software gain is the level the speakers get (volume 50 was "very high" on
  the first GNR).  The JJP build (Makefile) therefore plays its 100 at 10% of
  the samples (`VOLUME_FULL_PCT=10`, PAD-219: the scale was 0-40 with
  `DEF_VOLUME=20`, and 20 was already high on the GNR and 8 "at max" on
  cooltoy's Sonic; the operator's number is 0-100 as on Stern, `DEF_VOLUME=50`,
  `VOLUME_CEILING=100`) - nothing passes the ceiling: not `volume=`, not
  `--volume`, not the remembered level; a conf's `volume_max=` can only lower it - and a
  60 ms ALSA buffer (`ALSA_LATENCY_US`) where the Stern card keeps 500 ms,
  because `audio_pump()` keeps the buffer full and a new sound joins behind
  all of it; the buffer the device granted is logged (`audio: alsa buffer N
  frames (M ms)`).  On `--input jjpio` PLUS/MINUS are the VOLUME buttons, not
  a second LEFT/RIGHT: each press steps the level by 10 (`VOL_STEP`; to the
  next multiple of 10 that way) within the ceiling, plays the move sound at the new level,
  restarts the countdown, and draws an indicator over the middle of the card
  row - "VOLUME n / cap" and a bar, "VOLUME OFF" at 0 - for 2 s after the
  last press.  When it goes, the level is written to `--volume-file`
  (`/jjpe/perm/padselect.volume`, beside `padselect.last`; tmp + rename), and
  a level changed just before START is written at the choice; the next boot
  starts from it.  The indicator is up only after a press, never on its
  own: v1.16.0 (PAD-219) opened every JJP menu with it up for 3 s, to put
  the level on the glass while cooltoy's Sonic was "at max" whatever the
  card said, and once the scale itself was found to be the cause David had
  it taken out again.  A level no button moved is never written
  (`vol_touched`).  The file's second line, `conf N`, is the card's own
  `volume=` the level was set under (PAD-216): JJP's installer keeps perm on
  a same-game reinstall, so a card rebuilt at volume=8 still booted at the
  old card's remembered 40.  A remembered level is used only while the
  card's `volume=` (DEF_VOLUME when it names none) is still N; another card
  level, or a file with no second line (an older menu's), and the card's
  own `volume=` wins until the buttons are pressed again.  Every other backend leaves PLUS/MINUS moving the highlight
  (`padsw_test.py` checks Stern's).  The media step levels every JJP menu
  sound and music bed to a -3 dBFS peak (`mkjjpmulti.py media` passes
  `selectmedia.py prepare --peak-dbfs -3`; it was -12 until 2026-09-14, which
  with volume 20 put the menu's 40 ms click 20 dB under the pre-120 menu David
  called very loud, and on the GNR that read as no sound at all).
- **SOUND OFF on the glass.** A menu that asked for a sink (`--audio auto` or
  `alsa`) and has none draws `SOUND OFF: <why>` small along the top edge -
  the reason `audio_open` logged (`audio_missing()`); `--audio none`, a
  snapshot and the rig's fifo show nothing. And `audio_alsa_open` retries a
  device that refuses the buffer asked for at 120, 250 and 500 ms before it
  gives up (`PADSELECT_ALSA_LATENCY_MS` overrides the build's request, for
  the rig).
- **A maintenance reboot (JJP).** `padselect.sh --maintenance-reboot`, which the
  builder makes rungame.sh's 68/69 cases call before their `reboot`, writes the
  epoch into `$PERM/padselect.maint`; the next run of the hook consumes it and,
  when it is under `MAINT_MAX_S` old and `$LAST` names an image, takes that
  index as the choice and skips the selector (the sink lookup with it). Stale,
  future by more than five minutes, or no last choice: the menu, with a log
  line saying why. `PADSELECT_MAINT` / `PADSELECT_MAINT_MAX_S` for the test.
- **THE SINK (JJP).** A machine with the headphone kit has two sinks and the
  server's default is the kit's USB codec; JJP's `setup.pl` moves the GAME's
  stream to the onboard pci sink once the game is up. The hook
  (`padselect.sh`) does the same for the menu before it launches the
  selector: `pactl list short sinks`, the first line with "pci" in the name
  and "analog" on it, exported as `PULSE_SINK` (libpulse's default device,
  read by libpulse-simple and by ALSA's pulse plugin alike), and a hook line
  saying which. Five silent sticks were this (2026-09-14): the rig has one
  sink, so no rig proof could see it.
- **The pulse sink (JJP).** `audio_pulse.c`: libpulse-simple, hand-written
  prototypes (no headers on the box), `pa_simple_new` with tlength
  `PULSE_TLENGTH_MS` and prebuf/minreq a quarter of it; `space()` answers
  from the wall clock (stay `PULSE_LEAD_MS` ahead, drop the backlog after a
  stall), `write()` is `pa_simple_write` (a failure drops the stream and
  retries a second later). `--audio auto` on the JJP build (`AUDIO_PULSE`)
  tries it before ALSA; `--audio pulse` insists. The ALSA pulse plugin left
  the GNR silent through four sticks; this is the game's own path.
- **The pump thread.** `audio_pump()` from the main loop was the design until
  2026-09-14; a JJP machine's vsync-paced loop underran the 60 ms buffer and
  the stream through the pulse plugin stopped restarting (the GNR, silent).
  `audio_open` now starts a thread that pumps every `PUMP_MS` (5) under a
  mutex every entry point takes; the main loop's `audio_pump()` is a no-op
  while it runs, `audio_close` joins it before the sink closes. The JJP
  build also REOPENS the PCM on an underrun (`ALSA_REOPEN_ON_XRUN`:
  `alsa_reopen` = close + `open_pcm` with the same device and buffer, a fresh
  plugin instance) because after `snd_pcm_recover` the pulse plugin's
  bookkeeping leaves the stream stalled whatever the start threshold - the
  rig stopped 80 ms of every 200 recovered 7 times and then wrote almost
  nothing; a watchdog in `alsa_space` reopens as well when nothing has been
  accepted for `ALSA_STALL_MS` (3000; a fresh pulse stream pauses ~1.1 s
  after its first fill on the rig's sink, so not less) while open, since a stuck stream does
  not always report an underrun; and it sets the start threshold to one
  period (`ALSA_START_PERIODS`). The Stern card's sink keeps `recover`.
- **`--learn` (jjpio).** A frame bit that changes and is not one of the
  mapped buttons is queued as a RAW event (`EV_RAW(byte, bit, pressed)`,
  coded above `EV_COUNT` so the queue carries it as it is; the whole 64-byte
  frame, with a chatter guard) and the menu logs `INPUT byte N bit M pressed
  (not a menu button)`; every changed frame goes to the log as hex,
  rate-limited (`LEARN_LINES_PER_S`, `LEARN_LINES_MAX`). It drew that line
  on the glass for 3 s too, until David asked for it to go (2026-09-14
  evening). The JJP hook passes `--learn` when images.conf carries `learn=1`
  (the builder's `--learn`; off by default since 2026-09-15): the GNR's outside volume
  toggle moved no mapped bit and the menu could not say so (2026-09-14).
- **A button in two places (jjpio).** `key_start=3.0,3.4` - a comma and a
  second `<byte>.<bit>` - is the same button somewhere else (`jjp_byte2` /
  `jjp_bit2`): pressed when either line is low, and both places count as
  mapped for `--learn`. The GNR's lockdown-bar Action button is a second
  START that way (David, 2026-09-14).
- **`stubs_jjp.c`**: `codec.c` and `input_hw.c` as no-ops.  A PC has an
  `/dev/i2c-1` of its own and the SGTL5000 code must never be let near it.
- **`jjp_glibc.h`**, force-included: the host's glibc 2.39 headers redirect
  `strtol`/`sscanf` to `__isoc23_*` under `_GNU_SOURCE`, which a 2.34 card
  lacks (`tools/jjp_emu/build.sh` met it first).  It defines `_GNU_SOURCE`
  itself, before `features.h`: being first, it is where features.h runs, so
  each file's own define came too late and a glibc older than 2.39 (a Mac's
  Debian 12 toolbox) hid `memmem` from `colour.c` (PAD-449).  And
  `STBTT_fmod` is a local one-liner because 2.38 gave `fmod` a new symbol
  version.

`JJPROOT=<a mounted card image's root>` links against the card's own
libraries (every symbol version pinned) and lets `test/check_elf_jjp.sh`
prove that every STRONG undefined symbol resolves there; without it the host's
runtime libs are linked by soname and the ceiling (GLIBC ≤ 2.34, a NEEDED
whitelist without libEGL/libGLESv2, the x86-64 interpreter) still holds.
`test/check_elf_jjp_selftest.sh` builds a host program needing
`fmod@GLIBC_2.38` and requires the check to refuse it — a ceiling nobody has
watched say no is not a test.

`make check PLATFORM=jjp` = the ceiling + its selftest + `headless.sh`
(every case, natively — `test/native.sh` is the `$QEMU` stand-in that drops
the `-L ROOT`) + `padsw_test.py` + `jjpio_test.py` (a pty plays the board:
right/left/right/start → `chose 1`, every byte written back zero, a `key_*`
remap, no board at all → the default boots).  **`BUILD` must be a Linux
path** — DrvFs has no FIFOs and the padsw test makes one.  The card's paths
are baked in (`/jjpe/gen1/padselect/{images.conf,font.ttf,media}`,
`/jjpe/temp/padselect.choice`, `/jjpe/perm/padselect.last`); `make install
PLATFORM=jjp DESTDIR=…` puts the selector under `/jjpe/gen1/padselect/`.
The hook that runs it (`padselect.sh`, the bind of the chosen image's game
directory, the update refusal) is item 115.

**Proven in the JJP rig (2026-09-12)**, inside the GNR 3.03 jail on the
rig's Xephyr at 1920x1080 with the CUSE `/dev/jjpio100` and the switch shm
poked at `jjpcrt`'s bits: `egl: up after 1 attempt(s)` on the card's own
Mesa 21.2.6 (llvmpipe; 188 loops/s), `key: right/left/right/start`, `chose
1`, choice file 1, exit 0, 1935 frames read and 1935 zero frames written,
teardown to `alive.sh` 0; then the same run with `PAD_SELECT_NO_EGL=1`
(XPutImage, 62 loops/s).  The GNR hardware run is item 119.

### The hook: `padselect.sh` (item 115)

The JJP twin of `select.sh`, in dash — the shell `rungame.sh` is written
for.  The builder adds ONE line to root A's `/jjpe/gen1/scripts/rungame.sh`,
right after `$JJPEDIR/scripts/runonce.sh` and before `while true`:

```
[ -x $JJPEDIR/scripts/padselect.sh ] && $JJPEDIR/scripts/padselect.sh
```

**Executed, never sourced.** `rungame.sh` runs under `jjp.service` with
`Restart=always`; an `exit` inside a sourced file would take `rungame.sh`
down and loop the service.  A child's exit is nothing, and its mounts are in
the same namespace, which is all `rungame.sh` needs.

In order: with fewer than two `image=` lines it is silent.  Otherwise
**JJP's updater is masked** — `updater.sh` rsyncs or partclones the OTHER
root slot (image 1) and then `swapgrub.sh -p b`, so a JJP update would
overwrite the second image and boot it with no menu; a tiny script is
bind-mounted over `/jjpe/gen1/scripts/updater.sh` for the life of the boot
(a namespace change, nothing new on the disk) and tells the game's update
screen why through `rprogress`/`pcprogress`; `jjp_update=allow` in the conf
leaves the updater alone.  Then `jjpselect` (exit 0 = a choice, else image
0).  The chosen image's token: `rootA` (nothing), `rootB` (root B mounted rw
by the UUID in the card's OWN `scripts/fs_uuids.sh` at `/jjpe/multi/b` —
skipped when the tree is already there, which is how the rig pre-mounts it,
so one script serves both worlds), `rootB:<sub>` (a directory at root B's
top holding `<GAMENAME>/`).  Then `mount --bind <tree>/<GAMENAME>
/jjpe/gen1/<GAMENAME>` and what `runonce.sh` did on the primary's tree, redone
on the one the game now sees (the `vf` link into `/jjpe/perm`, chown, +x).
Every failure unwinds the bind and the mount and boots image 0 with one line
in `/jjpe/temp/padselect.log` (JJP's own log partition; rotated to `.1` past
1 MiB).  The selector's verbose log only with `log=` in the conf.

`test/padselect_sh_test.sh` drives it under dash and sh with a fake selector,
fake mount/umount/chown and directories for the partitions — 16 cases, from
the lookups through every unwind.  `make install PLATFORM=jjp` puts the hook
under `/jjpe/gen1/scripts/`.

