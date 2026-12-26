# Pedretti emulator rig (Tales of the Arabian Nights Remake)

Runs Pedretti's Tales of the Arabian Nights on this PC from the update zip the
maker publishes, or one PAD's Write made: the machine's own 64-bit ARM program
(`pp`, for a Raspberry Pi 5) under `qemu-aarch64`, on hardware this rig makes
up (`totan_shim.c`).  It boots to attract mode in seconds, takes switches,
deals balls, scores and plays its sound (PAD-2510).  The app's Emulate tab
starts it with `watch.sh`.  Alone it is hidden (the screen is a file, `shot.sh`
makes a picture) and muted.

    PAD_SLOT=1 PAD_HIDDEN=1 bash watch.sh <update.zip>
    PAD_SLOT=1 bash ctl.sh press 13
    PAD_SLOT=1 bash shot.sh out.png
    PAD_SLOT=1 bash stop.sh

Only version 0.992 is known; another one is refused by its program's checksum.
Funhouse 2.0's updates hold no program this rig can run.

## The scripts

* `watch.sh <zip>`: `prepare.sh` (unpack), `run_game.sh` (start, wait for
  attract mode), then `== Ready ==`.  Its exit codes are what the tab turns into
  words (`webui/emulate_pedretti_core.py`).
* `status.sh`, `stop.sh`, `cancel.sh`, `cache.sh`, `ctl.sh`: the tab's other
  buttons, with the Chicago Gaming rig's words (`tools/cgc_emu/README.md`).
* The board (`cgcboard.py`), the picture window (`cgcview.py`), the switch window
  (`cgcpf.py`) and the sound (`sound.sh`) are `tools/cgc_emu`'s, with
  `--rig pedretti`.
* `PAD_MODS=<folder>`: the folder's `pp`, this version with modes put into it, is
  played instead of the update's.  That is the Modes tab's Try it.
* `PED_AUDIO_FILE=<path>`: the sound goes to that file (raw s16 stereo, 48 kHz),
  the speakers stay silent.  `PED_FRESH=1` forgets the kept settings and scores.

## What the machine is, and what stands in for it

| the machine | the rig |
|---|---|
| a Raspberry Pi 5 | `qemu-aarch64-static`, in a root folder of the game's own (`run_game.sh`, `jail.py`), no network |
| Debian's libraries | `prebuilt/sys`: glibc and libgcc, see the NOTICE there |
| the display (libdrm dumb buffers, 1920x1080 RGB565) | a file with a header naming the picture on screen |
| SDL2's sound | a pipe or a file, at the speed of the clock |
| the switch, lamp and coil boards (serial) | the program's own switch bytes, lamp colours and coil flags, read and written in memory |
| the balls | four of them: the trough coil serves, `plunge` and `drain` are the player's hands |
| Scorbit, QR codes | answered with "not here" |

`totan_shim.so` is one library under four names; the program loads it once.
After changing `totan_shim.c`, run `python tools/pedretti_emu/build_rig.py`.

Things worth knowing:

* On blank memory the game opens in its service menu, as a new machine does.
  Escape leaves it; `run_game.sh` presses it.
* It takes no Start in the first second or two of attract mode.
* The flipper buttons are not in the game's switch map.  `z5_io_map_input_z5_to_wms`
  names them: left is input 8, right 16.  0 is pressed.  Left at 0, Start opens
  the tournament menu.
