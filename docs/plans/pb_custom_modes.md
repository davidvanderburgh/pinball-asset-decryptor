# Pinball Brothers custom modes (PAD-2032)

Rule-type custom modes (the `.mode` key=value files the Modes tab edits for
JJP and Spooky) for the Pinball Brothers titles: Queen, ABBA, Alien (PB I/O
boards) and Predator (FAST board).

## How it runs on the machine

- The game program (`pinprog`, FreeWPC rules on GNU Pth) gets the PAD preload
  `padvm_pbio.so`, the same one the PB video modes use. Its rules engine lives
  in `tools/padvm/pbmodes.h` and reads `pad/vm/padmodes.cfg`.
- The engine follows switch edges (PB I/O frames, or FAST `/sw:` lines on
  Predator) and the game's own state bytes (in game, tilt, bonus, player and
  ball up, valid playfield), and acts through the game's own calls: add score
  (BCD), play a sound, fire a coil, flash a lamp.
- The video program (`vidprog`, SDL2) draws a small panel with the running
  mode's name, shots and time, using a font found in the game's own folder.
- Modes don't need the video mode: they have their own cfg. A modes update
  and a video-mode update both write `pad/vm`, and the files add up, so both
  play.

## Ports

`tools/pb_modes/mkpbmodes.py port` finds the addresses in a stripped
`pinprog` by strings, table shapes and the call patterns of a known build
(`--ref`), and writes `tools/pb_modes/ports/<label>/port.json`. Every shipped
build has one: Queen 2.1G, ABBA 1.41/1.45, Alien 4.1/4.1.1/4.1.2, Predator
1.0/1.0.1. A build is matched by its program size and hash, so a mode can
never run on a program it wasn't made for. The port also holds `text_id`, a
hash of the program's `.text`, `.rodata` and `.data`: the emulator gives
Predator's program another loader path (patchelf), which changes the file but
not those, and the runtime accepts either match.

## The app

- `plugins/pb/custom_modes.py`: titles, mode folders (seeded from
  `tools/pb_modes/examples`), the shared checker (`mkspkmodes.check_modes`,
  engine `freewpc`), the build (stock update + preload + cfg → a PB update),
  and the Try folder for the emulator.
- `webui/modes_pb.py`: the Modes tab RPCs (`pb_*`), sharing the JS form with
  Spooky (`MakerModes` in `modes_jjp.js`).
- Emulate tab: `launch_file(path, vm_dir=)` passes `PADVM_DIR` to the rig.
- Help: `PB_MODES_HELP` when the manufacturer has `pb_modes`.

## Not here yet

Keys the engine can't do on PB yet (video, lamp colours, multiball, coil
hold, start_after …) are refused by the checker with a PB-worded line.

## Proof

`tools/pb_modes/proof_pbmodes.sh <vm dir> <out dir>` plays the Queen example
modes on a rig slot: start, shots, completion, a timeout, and a tilt.

Proven on the rig (2026-12-11), each with a mode started by an orbit, scored
(the game's own score rising by the mode's points), completed with its bonus,
and ended by a tilt, the panel drawn in the game's own font: Queen 2.1G,
Alien 4.1.2 (the stripped program), ABBA 1.45 and Predator 1.0.1 (FAST).
