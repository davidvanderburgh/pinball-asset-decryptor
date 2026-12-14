# Pedretti Gaming (`pedretti`)

Funhouse 2.0 "Rudy's Nightmare" is a kit for a Williams Funhouse, made by
Pedretti Gaming with FAST (WPC-89 CPU board) and PinSound (PinSound XL board,
which carries the Raspberry Pi running the game program `pinterface`).
PAD-2105.

## The update file

`pinball-fh2-<ver>.code` is a plain gzip of a tar holding an `update/` tree,
copied to the root of the kit's USB stick. The board unpacks it over the
installed game ("SYSTEM UPDATE EXTRACTING").

- **1.0** (`pinball-fh2-10.code`, 536 MB) is the full game: `update/wipe`,
  `update/Funhouse_20.pspack`, `update/Funhouse_Original.pspack`,
  `update/pinball/pinterface` and `assets/fh2/` (videos, pictures, fonts,
  emulation), `update/pinsound/` (the sound player `playPinSound` and its
  encrypted `.pinsound` files) and `update/fast/*.hex`.
- **1.1** (`pinball-fh2-1010_1.code`, 2.7 MB) is a patch: a new
  `pinterface` and some emulation assets, no `wipe`, no packs.

Members are owned by `janos:janos`; dirs 755, files 644.

## `.pspack` sound packs

The whole file is XOR'd with one byte (`0x40` for `Funhouse_20`, `0xB5` for
`Funhouse_Original`); the key is the first byte XOR `'P'`. Decoded:

```
PINSOUNDPSPACK\n2\n<name>\n<id>\n<12-digit total size>\n0.0\n0.0.0\n\nEOH\n
type\tT|offset\tO|size\tS|addr\tA|filepath\tP|\n      (one per entry)
\nEOM\n
<data>                                              (offsets from here)
```

| Type | What | How PAD treats it |
|---|---|---|
| 1 `.ogg` | a sound, `/voice\|sfx\|jingle\|music/<addr>-<nnnn>_<name>/<file>.ogg` | extracted, replaceable |
| 2 | its `__PREVIEW.ogg` twin, XOR'd with the key a second time | rewritten with the new sound |
| 1/3 `config.pinsound` | libsodium secretbox, the pack's settings | carried through untouched |

`Funhouse_20` has 364 sounds, `Funhouse_Original` 224 (the 1990 game's,
named `__LEGACY.ogg`). There is no checksum in the pack (the header id is a
timestamp) and the player links no CRC code; an unchanged pack rebuilds byte
for byte (`pspack.build`).

The game's start-up "ASSET CHECK" hashes (SHA-256) videos, pictures,
generated fonts and emulation files, not sounds or packs. So Write refuses
any change outside `sound packs/`.

## Pipelines

- **Extract** unpacks the tree except the packs, and decodes each pack into
  `sound packs/<pack>/` (sounds only). The Audio tab's slots are that folder.
- **Write** diffs against the baseline checksums, rebuilds each changed pack
  from the original `.code`'s copy, and writes a patch `.code` holding just
  `update/` and `update/<pack>.pspack`, shaped like the kit's 1.1 patch. The
  name keeps the `pinball-fh2-` prefix and only `[A-Za-z0-9_-]`.

## Not proven

The sound player needs its board's PSoC microcontroller on a serial port
and exits (404) without it, so the rebuilt pack was proven by parsing and
byte comparison, not by playing it on an emulated kit. The board's updater
is in the base image, not in any update, so how it picks among several
`.code` files on the stick is unknown.

# Tales of the Arabian Nights Remake (PAD-2106)

Pedretti Gaming's remake with Planetary Pinball Supply runs CGC's "Z5"
engine (the one in Cactus Canyon Remake's `pin`) as `pp`, an unstripped
aarch64 program on a Raspberry Pi 5, installed at `/home/pi/pp/`.

## The update zip

Pedretti's support site links each update as a zip (0.9.82, 0.9.92):
`update/pp`, `update/version.json` (`"filename": "BAZAAAR-v0.9.92.tar.gz"`),
`update/andata/{dtt.so,i2c.so,usb.so}` and `update/game-updater-v2/*.sh`.
The user copies `update/` to an empty USB drive and picks 2026 REMAKE MENU >
NETWORK > UPDATE FROM USB DRIVE. `pp` copies each file from `/mnt/update/`
(logging "FILE %s NOT FOUND, SKIPPING" for a missing one). The USB path
checks no hash; the only CRC loader (`z5_file_malloc_load_crc`) is used just
by the network update check.

- **`usb.so`**: Cactus Canyon's sound bank. `pp`'s `dcsxor13_keys_32` equals
  `cc_usb_audio.DCSXOR13`; `dcs_load_samplefile` decodes it with no CRC.
  350 records (0.9.92) of 48 kHz mono 16-bit PCM, named after the WPC
  sound calls (`TUNE_MAIN_PLAY_a`, ...).
- **`i2c.so`**: the sound scripts (`dcs_load_plfile`), Cactus Canyon's
  format; Write moves their waits on when a sound's length changes.
- **`dtt.so`**: Cactus Canyon's `cgc.so` container and cipher (same keys,
  same CRC) with magic `NADP`; members `wmsimg.bin`, `newimg.bin`,
  `gels.bin`, `an_font.bin`, loaded by `z5_ramfile_tarload`. The picture
  index is the `game_art` symbol in `pp` (1,287 × 60 bytes, Cactus Canyon's
  layout). Pixel rules are in `cc_art`'s docstring.

## Pipelines (`totan.py`)

- **Extract** unzips `update/` as it is, then decodes `usb.so` into
  `sounds/` (WAV) and `dtt.so` + `pp` into `pictures/` (PNG).
- **Write** rebuilds `usb.so` / `dtt.so` from the project's copies with the
  changed files in (Cactus Canyon's `repack_usb` / `repack_art`), retimes
  `i2c.so`, and writes the original zip again with those swapped and
  `update/` at its top. A full update, not a patch: the picture index is
  baked into `pp`, so `dtt.so` always travels with its own `pp`, and the USB
  update copies the whole folder anyway. A file changed by hand in the
  project's `update/` goes in as it is.

## Not proven

No emulator runs a Pi 5 TOTAN, so the rebuilt files were proven by decoding
them again and comparing bytes, not by playing them on the machine.
