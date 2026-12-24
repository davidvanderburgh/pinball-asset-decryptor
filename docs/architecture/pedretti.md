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

## Clips, pictures and the asset check (PAD-2163)

The game program `update/pinball/pinterface` (32-bit ARM, a Buildroot build
for a Pi 4) checks its assets when it starts ("ASSET CHECK" / "FAILED",
`sha256_map`, `sha256_map_init`). It reads each file through an `ifstream`
into OpenSSL's `SHA256_Init/Update/Final` and prints it with `sprintf`, and
the hash it expects is written in the program as plain 64-digit lower-case
hex, near the file's path. Matched by value against the real 1.0 files
(`assetcheck.py`):

| files | in 1.0 | hashed in the program |
|---|---|---|
| clips, `videos/**.mp4` (H.264, 1280x390, 25 fps, no sound) | 311 | 309; not `mystery/mystery _extraballislit.mp4`, `amode/amode_speedrun.mp4` |
| pictures, `.png` (`pictures/` 75, `emulation/` 23, `generated_fonts/` 35) | 133 | 130 |
| font sheet indexes, `.sprites` | 22 | 20; `score_big.sprites` and `flare.sprites` share one |
| fonts `.ttf`, `.xml`, `.txt`, sounds and packs | | none |

1.0's program (5,155,612 bytes) and 1.1's (3,344,848 bytes) hold the same
460 hashes. 1.1's patch also ships `emulation/` pictures and
`emulation/dot/Fh_Remake_BG_1_15fps_1280x390.mp4`, whose hash is in neither
program.

So a changed clip or picture passes once its old hash in the program is
replaced by the new file's: same length, nothing else in the program moves.
Write takes clips (`videos/`, `emulation/`) and pictures (`pictures/`,
`emulation/`) this way. A file whose hash isn't in the program isn't checked
and goes in as it is. A hash written twice, or shared with an unchanged file,
is refused. The font sheets (`generated_fonts/`) are left out: a `.sprites`
index cuts each one up. The tabs don't list them, and Write refuses them
along with every other file.

Tales of the Arabian Nights Remake has no clips: its update holds no video
file, and its display is drawn from `dtt.so` pictures.

**Check image** and **Best quality** (PAD-2362) read the clips with
`pipeline.extract_videos`, straight from the `.code`'s tar. For the stock side
of the search, `extract_stock_videos` also takes the clips of any other kit
update beside the stock file that the stock file lacks. Write carries those
into a build, so without this 1.1's `emulation/dot` clip would be listed as
one of the user's replacements. The search compares clips in the shape of the
display (`source_match.slot_shape`): a 16:9 file fitted into 1280x390 has wide
bars at its sides.

## Pipelines

- **Extract** unpacks the tree except the packs, and decodes each pack into
  `sound packs/<pack>/` (sounds only). The Audio tab's slots are that folder.
- **Write** diffs against the baseline checksums, rebuilds each changed pack
  from the original `.code`'s copy, and writes a patch `.code` holding just
  `update/` and `update/<pack>.pspack`, shaped like the kit's 1.1 patch. The
  name keeps the `pinball-fh2-` prefix and only `[A-Za-z0-9_-]`.
  Changed clips and pictures go in as themselves under their folders, with
  the game program carrying their new hashes (`pinterface` 0755, the rest
  as the original's, owner `janos`). The program patched is the original's,
  unless a newer kit update sits beside it (a `pinball-fh2-*.code` with a
  newer program checking the same files, like 1.1): then that one's, and
  its other files go in too, so the kit isn't sent back to an older game.

## Not proven

The sound player needs its board's PSoC microcontroller on a serial port
and exits (404) without it, so the rebuilt pack was proven by parsing and
byte comparison, not by playing it on an emulated kit. The board's updater
is in the base image, not in any update, so how it picks among several
`.code` files on the stick is unknown.

The game program wasn't run with a patched hash (PAD-2163). It is a
Buildroot build that needs Boost 1.79 (no distribution ships it for ARM), and
the FAST board on `/dev/ttyACM*`. The check was read from its imports, and
from 459 of its hash strings matching the real files' SHA-256. What it does on
a FAILED check (stop or carry on) is unknown, so Write keeps every check
passing.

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

## Custom modes: the map and how to prove it (PAD-2384)

Not in the app yet. `pp` is the same engine as Cactus Canyon's `pin`, so the
rules host (`plugins/cgc/padrules_z5.c`) and the shared core fit it. What
follows was read from `pp` 0.992 (sha256 11fcf06f…), which has its symbols.

- **The same, found by name:** `NVP_get_scores` 0x167dec, `z5_nvram_read`
  0x168158, `sys` 0x777540, `sys_get_players` 0x18242c, `sys_get_player_up`
  0x182490, `sys_get_ball` 0x18255c, `z5_sw_get` 0x15ce2c (0 to 0x50),
  `z5_sol_fire` 0x15be88, `z5_sol_hold` 0x15bfec, `z5_sol_off` 0x15bf54,
  `sys_sound_req` 0x198458, `z5_gameloop` 0x1523b8,
  `game_gameloop_post_sleep` 0xaa5dc. Names are in `hook_switch_names`
  0x329b50, `hook_lamp_names` 0x32a3b0 and `hook_coil_names` 0x328b00.
- **Different offsets:** the ball is at `sys` + 0x170, not + 0x120. Use the
  getters.
- **Different lamps:** there is no `z5_lamp_override` and no
  `*_wms_to_cgc_map`. Lamps are colour LEDs: `sys_lamp_on(lamp, matrix)`
  0x1884e0, `g_lamp_matrix` 0x76fc58, `an_lamp_to_led_map` 0x251f78,
  `z5_led_isr` 0x14f650. A mode's lamps have to be put on after the game
  writes its LEDs. That path is not read yet.
- **Loading the library:** the service starts `/home/pi/pp.sh`, and an update
  only writes inside `/home/pi/pp`, so it cannot change that script. The idea
  to test is adding the library to `pp`'s own needed-library list. Read
  `update/game-updater-v2/game-update.sh` first (its checksum, file list and
  what it does when a start fails).

It starts without a Raspberry Pi: `scripts/totan_boot_pad2384.sh` runs `pp`
under `qemu-aarch64` from a public SD image, past "load end" and
`sys_setup()` into its main loop, without its FAST boards. Left to do, in
order:

1. **A picture.** Frames are blank. The first suspect is the display stand-in
   (`scripts/totan_shim_pad2384.c`), which keeps its own buffer number.
2. **Switches.** Stand in for the FAST boards on `/dev/ttyAMA2` to `4`, or
   set the switch entries in memory.
3. **A game.** Start one, then read score, players and ball by the getters.
4. **Lamps.** Prove the LED path, then run the same host with a TOTAN port:
   score, lamps and shots, the checks Cactus Canyon passed.
