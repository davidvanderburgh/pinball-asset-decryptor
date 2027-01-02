# Chicago Gaming emulator rig (the WPC remakes)

Runs Chicago Gaming's remakes of the Williams WPC-95 games on this PC from
the card images CGC publishes: the machine's own ARM program under
`qemu-arm`, on hardware this rig makes up (`cgcshim.so`).  It boots to
attract mode and takes switches: coins are booked, Start serves a ball from
the trough, the launch button fires the autoplunger, drains return balls
(PAD-273).  The app's Emulate tab starts it with `watch.sh` (PAD-2382), with a
picture window, a switch and lamp window and live sound.  `run_game.sh` on its
own is hidden (the screen is a file; `shot.sh` makes a picture) and muted.

| title | card image | status (2026-09-30) |
|---|---|---|
| Medieval Madness 3.0 | `MedievalMadness300Installer.img` | attract, coins, serve, launch, drain, ball save |
| Attack From Mars 1.0 | `AttackFromMars100Installer.img` | attract, coins, serve, launch, poppers, tilt, player 2 (PAD-1695) |
| Monster Bash 1.03 | `MonsterBash103Installer.img` | attract, coins, serve, launch, poppers, Dracula, drain, ball 2 (PAD-1174, below) |
| Cactus Canyon 1.13 | `CactusCanyon_cc113_9-2-25_card.img` | attract, coins, serve, plunge, poppers, drain, full games (PAD-1170, Z5 engine below) |
| Cactus Canyon 1.1.7 (Lyman Sheats) | `Lyman_Sheats_1.1.7.img` | attract, coins, serve, plunge, tilt, a full game to the match, changed songs heard (PAD-2432, below) |

## The app's scripts (PAD-2382)

* `watch.sh <image>`: unpack, start, wait for attract mode.  Its exit codes are
  what the tab turns into words (`webui/emulate_cgc_core.py` `EXIT_TEXT`).
* `stop.sh`, `cancel.sh`, `status.sh`, `cache.sh`: the tab's other buttons.
* `ctl.sh`: switches, balls and pause, through `cgcboard.py`.
* `cgcview.py` is the picture window, `cgcpf.py` the switch and lamp window
  (`tools/ap_emu/appf.py`'s page), `sound.sh` the sound (`tools/pbio_emu/pbioaudio.py`).
  `tools/cgcpf_emu` uses the same ones with `--rig cgcpf`.
* `PAD_MODS=<folder>` loads that folder's `*.so` into the game.  A folder with a
  `build.cmd` holds sources: `buildmods.sh` compiles them against the unpacked
  game's own libraries first.  That is the Modes tab's Try it.
* The mode libraries a card's own `launch.sh` (`service.sh`) preloads are loaded too.

## What the machine is

A BeagleBone Black (TI AM335x, armhf, Debian 7.5, glibc 2.13).  The card's
third partition holds `/emmc.img`, the image the installer writes to the
eMMC; its second partition is the game's Debian, and `/home/debian/emumm`
is the game: `emumm` (Steve Ellenoff's WPC-95 emulator - a 6809 running the
original Williams ROM, PinMAME's WPC core underneath - with CGC's colour
LCD, menus and DCS-replacement sound on top), the ROM, `cgc.so` (CGC's
art), `*data/` (sounds).  The program keeps its symbols.

Cactus Canyon 1.1.7 is built differently: a buildroot system with glibc
2.38, one ext4 partition on the installer with the payload at
`/opt/pinstall/emmc.img`, the game in `/opt/pin`, no Williams ROM, and a
program with no symbols.

| the machine | the rig |
|---|---|
| the BeagleBone | `qemu-arm-static -L <build>/sysroot` (the card's own libraries) |
| McSPI + 4 GPIO banks through `/dev/mem` | `/dev/zero`-backed memory; the once-a-millisecond board exchange (`io()` on MM, `sam_io()` on AFM/MB) returns at once, patched at its entry by name |
| the SPI FRAM (the game's NVRAM: settings, audits, high scores) | a model of the chip at the program's `spix`/`spi_cs_*` byte exchange, backed by `$CGC_ROOT/nv<slot>/<title>/fram.bin`, kept |
| the 1280x768 LCD (libdrm dumb buffers on `/dev/dri/card0`) | the `drm*` calls answered by the shim; the three RGB565 buffers live in `$CGC_RIG/fb` with a header naming the one on screen (`cgcshot.py`) |
| the playfield and backbox boards | the program's own switch array, written by the shim: `sw.py` |
| the speakers | SDL's dummy audio driver |
| `/tmp/z4.log` | a private `/tmp` per rig (`$CGC_RIG/tmp`) |

`prepare.sh` mounts the card **read-only** on two nested loop devices and
copies only the game folder and the ~50 libraries it loads (~270-320 MB a
title).  PAD-Runtime's disk is small: check `df -h /var/tmp` first.

## The board (cgcshim.c)

* **Switches.**  A set bit in the array is a closed switch, except an opto,
  which reads set when clear.  At power-up the program leaves the array as
  the machine at rest (balls home, coin door closed); MB's leaves its optos
  blocked and its ROM then says CHECK FUSES F101 AND F109 ... OPTO 12V
  SUPPLY, so the board clears every opto it knows before the balls go home.
* **Names.**  `cgcroms.py` reads the switch, flipper and coil names out of
  the Williams ROM's own test-menu tables (English page; entry 0 of each
  table is its "invalid number" text - MM's coil 1 is AUTO PLUNGER, coil 2
  TROUGH EJECT).  `sw.py list` prints them.  With no ROM on the card (Cactus
  Canyon 1.1.7) the same tables are read out of the game program.
* **Balls** - counting, not physics.  `cgctitles.py` builds `$CGC_BALLS`
  from those names: the trough (TROUGH BALL 1-4, closed = a ball), the
  TROUGH EJECT coil (kicks position 1 at once, the rest roll down after
  400 ms, the ball reaches the SHOOTER LANE after 600 ms - a game that sees
  nothing move re-kicks; a second kick stacks a ball behind one already in
  the lane, as on the machine), the AUTO PLUNGER coil (shooter lane -> in play),
  kickouts (MM: LEFT POPPER, RIGHT EJECT, CATAPULT; CC: MINE and SALOON
  POPPER on coils 6 and 8; MB: RIGHT POPPER 16, LEFT EJECT 15), two-position
  motors (MM drawbridge; MB bank and Frankenstein table; `mechs=coil:rest:far`,
  optionally `:leave:travel` in ms, default 60 and 700), and a toy on a track
  (MB's Dracula: `tracks=fwd:back:pos1/pos2/...`, home first; it moves while
  its coil is ON, 150 ms of that per position, so a game's PWM drive moves it
  too).  Coil pulses are read at 1 kHz; `$CGC_RIG/events` logs one line per
  pulse, and one per motor or track reaching or leaving a switch.
* **Debugging the model.**  `CGC_BALLS='<line>' run_game.sh` runs a ball model
  by hand instead of the title's; `CGC_TRACE=1` adds every coil's release to
  `events` with how long it was on (`<ms> sol <n> off <on-ms>`).
* **First boot.**  A new FRAM makes the ROM restore factory settings and
  wait; `run_game.sh` presses ENTER, then ESCAPE until the lamps run, as an
  operator would, once per slot and title.
* **Ready.**  Every WPC ROM here ignores Start for a while after its lamps
  run (MM, AFM: ~450 frames from power-up; the rig's 5 s settle covers it).
  Monster Bash's does for ~800 frames after its lamps first light, whatever
  the board says, so its title entry has `ready_frames` and `run_game.sh`
  returns only once the game is past it: a Start pressed then is taken.

## Monster Bash (PAD-1174)

What PAD-273 and PAD-1170 took for the Frankenstein table was three other
things, each proven on the rig:

* **Its coil numbers.**  The ROM's coil-name table leaves out solenoid 4
  (unused on this machine): its entries run 1, 2, 3, 5, 6 ..., so LEFT GATE
  and every coil after it is one higher than its place in the table.  The
  ROM's own solenoid test (T.4) shows it: "09 TROUGH EJECT" fires coil 9,
  "01 AUTO PLUNGER" coil 1, 04 and 07 (KNOCKER) are skipped.  `cgctitles.py`
  carries the gap (`coil_gaps`) and the rig's `names.json` uses the machine's
  numbers.  MM's and AFM's tables have no gap.
* **The right popper.**  Its switch (36) is an opto the program powers up
  reading blocked: the game saw a ball there and kicked coil 16 (the popper)
  every 1.5 s - the pulse that read as FRANK. MOTOR through the gap.  It is
  now an opto read empty, kicked out by 16; LEFT EJECT (28) by 15.
* **Start.**  The ROM ignores Start for its first ~29 s (above); the rig
  pressed it at ~8 s.  `bootcheck.sh` and every later press now land after it.

Dracula rides a track: DRAC. MTR. FORWD. (21) and BCKWD. (22) over DRAC.
POSITION 1 (78, home) to 5 (74).  A ball in the left eject sends him forward,
and the eject waits for him to move.  The Frankenstein table (FRANK. MOTOR 17,
TABLE DOWN 83 at rest / UP 84) and the up/down bank (18, UP 81 at rest / DOWN
82) keep the two-position model; nothing in the runs here asked either to
move.

## Cactus Canyon: the Z5 engine (PAD-1170)

Cactus Canyon runs `/home/debian/pin`, CGC's own C engine ("Z5": no 6809;
the Williams ROM `ccdata/rom/cc_g11.1_3` is there for its names and text).
The shim finds `z5_main` and takes a second hook map (cgcshim.c, "Z5"):

* **FRAM**: `z5_spix` / `z5_spi_cs_*` - the same chip model, 8 KiB used.
* **Playfield switches**: `z5_spi_packet_xfer` is answered with the
  playfield PIC's reply (0x43, 12 data bytes, their sum; bytes 1-8 the
  matrix, active low).  Without a valid reply pin never reads the matrix.
* **Cabinet switches** (coin door, Start, flipper buttons):
  `z5_gpio_xfer`'s two input bytes.
* **Numbers**: pin's own tables at power-up map WPC numbers to its inputs
  and outputs (`z5_sw_wms_to_cgc_map`, `z5_sol_`, `z5_flash_`, `z5_lp_`),
  so `sw.py` and `$CGC_BALLS` speak WPC numbers as for the other titles.
  `shim.log` lists the switch map.
* **Optos**: every input carries pin's flags: 0x20 an opto, which the game
  reads *active when blocked*, 0x10 its contact inverted.  The shim sets
  what the game should read (closed = a ball there) through both, so the
  ROM's `*` marks are not used.  Getting this backwards is what trips a
  hand-made board: with the trough read inverted pin serves at power-up,
  with the poppers inverted it kicks both of them in a ball search.  At
  rest: 32-35 a ball each, 31 (TROUGH EJECT) clear - all five alike is
  OPTO TROUGH BAD - poppers 41/42 empty, 22 and 24 closed.
* **Lamps**: the drive bit (+0x2e of each lamp entry); `z5_lamp_get` reads
  a field that stays 0.  pin lights a few lamps as its tables load, so
  `run_game.sh` takes attract as the lamps *moving* once the board rests.
* **Unaligned LDRD/STRD/LDM/STM**: pin stores scores with STRD at 2-aligned
  addresses (`bcd_clear`, every ball start).  The BeagleBone's kernel fixes
  those up; qemu-arm raises SIGBUS, so the shim's handler does the access
  byte by byte and steps past it, as the kernel would (`shim.log`: "fixed
  up").
* No USB saloon kit (the Bart toy mech): pin says SALOON MECH NOT FOUND at
  ball start and plays on without it.

### Cactus Canyon 1.1.7 (PAD-2432)

* **Names.**  The program is stripped, so `prepare.sh` runs `cgcsyms.py` on
  the build cache's copy, which adds a symbol table from a list of known
  builds.  A build it does not list is refused; add its addresses to
  `BUILDS` there.
* **Display.**  It flips pages (`drmModePageFlip`) and waits for the flip
  event, which the shim answers a frame later.
* **ARM code.**  Its LDRD/STRD/LDM/STM on unaligned addresses are fixed up
  as the Thumb ones are (`fixup_arm`).
* **Threads.**  `libgcc_s.so.1` is needed when a thread ends; `prepare.sh`
  copies it.
* **Volume.**  Fresh settings are close to silent, and the volume buttons
  only work with the coin door open: `sw.py off 22`, tap `D7`, `sw.py on 22`.
* The warning SALOON MECH NOT FOUND stays on screen: the rig has no USB
  saloon.  The game plays normally under it.

## Using it

As root in PAD-Runtime (`wsl -d PAD-Runtime -u root`), with `PAD_SLOT` and
`PAD_LABEL=PAD-n` set as for every rig:

```bash
bash tools/cgc_emu/prepare.sh /mnt/d/Pinball/images/CGC/MedievalMadness300Installer.img
bash tools/cgc_emu/build.sh                  # developers: rebuild cgcshim.so
bash tools/cgc_emu/run_game.sh <build>       # returns at attract (15 s; 65 s the first time)
python3 tools/cgc_emu/sw.py coin 4
python3 tools/cgc_emu/sw.py tap start
python3 tools/cgc_emu/sw.py tap "launch button"
python3 tools/cgc_emu/sw.py tap "left slingshot"   # any name from `sw.py list`
python3 tools/cgc_emu/sw.py drain
python3 tools/cgc_emu/sw.py on enter         # coin door: D1..D8, flippers F1..F8
bash tools/cgc_emu/shot.sh /mnt/c/tmp/mm.png --scale 2
bash tools/cgc_emu/status.sh
bash tools/cgc_emu/killgame.sh
bash tools/cgc_emu/bootcheck.sh <build>      # VERDICT: attract, coins booked, a ball served
```

`CGC_FRESH=1` on `run_game.sh` starts the slot's settings over.  Never
`pkill qemu-arm`: other rigs run it; every stop here goes by `CGC_MARK`.

`CGC_AUDIO_FILE=<path>` sends the game's mixed sound to that file (SDL's disk driver: raw 48 kHz
16-bit stereo, still muted) for proofs of what it plays, at real time (`CGC_AUDIO_DELAY`, ms per
buffer, 21 by default; 0 runs ~150x real time and the file is mostly gaps).  The rig's level is low
(peaks of a few hundred), so detect sounds by correlation or a tone, not by loudness.
`CGC_STRACE=1` logs the program's system calls to `game.out` (which files it opens).
Cactus Canyon's ball sits in the shooter lane (shooter-lane loop, command 1) until a skill shot;
slings alone do not start the main-play song (PAD-2095).

## Video modes (PAD-1676)

`CGC_PRELOAD=<lib.so>[:...] run_game.sh` preloads libraries in front of the shim, as a card's `launch.sh` preloads its
`pad_video_modes.so` (built by the CGC Write from a project's video mode). `ramdump.c` is a probe for finding a title's
RAM: built against the card's glibc like the shim and preloaded beside the game, a file `/tmp/pad_ramdump.req` in the
rig's private /tmp makes it write the 6809's memory to `/tmp/pad_ram.bin` (a line `w ADDR HEX...` in the request writes
first). `scripts/proof_pad1676_rig.py` is the video mode's proof on Medieval Madness; `docs/plans/pad1676_cgc_video_modes.md`
has the addresses and the results. `scripts/proof_pad1695_rig.py` proves the other three (and Medieval Madness's pay to
player 2); `docs/plans/pad1695_cgc_video_modes_other_remakes.md` has their maps, how each was read and the results.
AFM's ball saves every early drain: a player's ball is ended on the rig by tilting it (`sw.py tap 14 120` four times,
then `sw.py drain`).

## Remote buttons (PAD-2513)

`cgc_buttons.c` lets the app press the coin-door service buttons (Back, Minus, Plus, Enter) over remote access. It is
a library loaded with the game (`service.sh` gets one `LD_PRELOAD` line, `core/ssh_cgc.py hook_buttons`). It hooks the
one function that turns the wheel of the game: `Exec6809` on Medieval Madness, Attack from Mars and Monster Bash,
`z5_gpio_xfer` on Cactus Canyon 1.13. After the board has been read it adds the asked-for press to what the game sees.

- `/dev/pad-buttons`: one line, `<mask hex> <until, 1/100 s of uptime> <door bit> <door value>`. Bits 4 to 7 are
  Back, Minus, Plus, Enter and bit 8 is the coin door (1 is open). A press longer than 3 s is ignored.
- `/dev/pad-buttons.state`: the buttons as the game sees them, written twice a second.
- Both live in `/dev` because that is memory on these systems, and nothing is written if it isn't.
  `PAD_BUTTONS_DIR` moves them (`run_game.sh` sets it).

Pulp Fiction (no symbols in its program) and Cactus Canyon 1.1.7 are left alone. Build it with
`python tools/cgc_emu/build_buttons.py <sysroot>` and commit the `.so` and the `.sha256` together.

## House rules (PAD-2815)

`cgc_house.c` lets the app read and change seven operator settings (balls per game, extra balls, ball save, tilt
warnings, volume, free play, competition) of all five games, Pulp Fiction included, while the game runs. It is a second
library loaded with the game. It works on the game's own main thread, between two turns of its loop, and has the game
store each setting the way its service menu does.

- `/dev/pad-house`, written by the app: `<number> <name>=<value> ... end`.
- `/dev/pad-house.state`, written by the library: `pad-house 1 <uptime, 1/100 s> <idle> <number> <result>`, then
  `<name> <value> <smallest> <largest>` a line. Results: 0 none yet, 1 done, 2 a game is being played, 3 not
  understood or out of limits, 4 not held. On 2 and 3 nothing was changed.
- It knows a game by bytes of its program. On a version it doesn't know it does nothing, and writes no state.
- `PAD_HOUSE_DIR` moves the two files for the rig.

Build it with `python tools/cgc_emu/build_house.py <sysroot>` and commit the `.so` and the `.sha256` together.

## On a Mac (PAD-2501)

The app runs these same scripts in a container there: see
[tools/rigbox](../rigbox/README.md).

## Not done yet

* The colour: the shots show CGC's green DMD dots; whether the card's
  default is a colour palette (`cgc.so` replacement art) was not checked.

## Save states and the saved boot (PAD-2502)

* `cgcsavestate.sh <slot>` and `cgcrestorestate.sh <slot>` freeze and thaw the
  game with criu (`cgcthaw.sh` runs in the game's own namespaces); `cgcslots.sh`
  lists, renames and deletes. The slots are in `saves/<title>/<slot>`.
* `cgcwarm.py` keeps one state of its own after a boot and starts the next run
  from it when `core/warm_start.py` allows. What a boot is made of is in
  `plugins/cgc/warm_start.py`. `PAD_WARM=1` turns it on; the app does.
* Measured, start to picture: Monster Bash 41 s to 2 s, Cactus Canyon 16 to 4,
  Medieval Madness 14 to 5.
* The Mac's container (`tools/rigbox`) has no criu, so every start there is a
  boot, and the app's Save states card is off.
