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

The rebuilt pictures and sounds were proven by decoding them again and comparing
bytes, not by playing them on the machine.

## Custom modes (PAD-2384)

`pp` 0.992 is the same engine as Cactus Canyon's `pin`, so the rules host is
the same source, `plugins/cgc/padrules_z5.c` (its `__aarch64__` halves), around
the shared core `tools/padvm/padrules.h`. `pp` exports its names, so the
library finds them with `dlsym`. Only 0.992 is accepted: the port holds a
checksum of the program's code, which the Text tab's edits do not touch.

**Getting it onto the machine.** The USB update copies `pp`, `andata/dtt.so`,
`andata/i2c.so` and `andata/usb.so`, and nothing else in the `update` folder
but its own updater scripts. So everything goes inside `pp`
(`tools/pedretti_emu/modes/mkpedmodes.py`):

    [stock pp, with a stub in the unused room after its code]
    [pad_rules.so] [the modes, as data] [48-byte tail: where each one is]

The stub (`totan_stub.c`) is the program's first init function. It copies the
library into memory, loads it and goes on with the program's own start. If any
part is missing or broken, the stock game runs. Write does this on its own
copy, so the project's `update/pp` never holds modes.

The library and the stub are built once by `build_totan.py` into `prebuilt/`.
`sources.json` there holds the checksums of what they were built from, and a
test fails when a source moves on without them.

**What differs from Cactus Canyon:**

- The ball number is at `sys` + 0x170. The getters are used instead.
- Lamps are colour LEDs, 304 bytes each at `g_z5_led`: a mode at +4, six layers
  of 40 bytes from +8, and a colour slot at +0xf8. A mode's lamp switches its
  LEDs to the bottom layer and writes the colour slot, and gives the game's
  setting back when it lets go.
- Light-beam switches read 1 while the beam is clear.
- `sys_sound_req` obeys the game's sound priorities, so a mode's sound is not
  heard while a more important one plays.

**Video modes (PAD-2510).** The player is Cactus Canyon's
(`plugins/cgc/vm_cgc_runtime.h`), built into the same `pad_rules.so`. The video
mode itself is data beside the custom modes (`plugins/pedretti/video_modes.py`):

    [PRV1, 16 bytes] [the custom modes, or nothing] [PVM1, the video mode]

With no video mode the data is the custom modes alone, as before. An update
takes one video mode. Every third ball in the Bazaar eject starts it. The game
is paused meanwhile, and its own Bazaar award follows when it ends. It pays
points only: no add-a-ball or extra ball. Funhouse 2.0's own program has
no dots for the player to draw in, so Write says its video modes are left out.

**Proving it without a machine.** `tools/pedretti_emu` runs `pp` under
`qemu-aarch64` on made-up hardware, the same rig the Emulate tab uses (its
README has the commands). The log shows the score, lamps, coils, sounds and the
library's own lines.

An earlier stand-in started it with blank memory and printed every setting as
the game held it. That is how the changed default settings were checked
(PAD-2424): 157 of 157 rows, stock and with every one changed. Funhouse
2.0's `pinterface` was checked the same way under `qemu-arm` in a 32-bit Ubuntu
userland with a stand-in for its PinSound service. It writes each setting to
`/tmp/pinsound/eeprom/<number>` as it starts: 92 of 92 on 1.0, 95 of 95 on 1.0.10.

## Custom modes on Funhouse 2.0 (PAD-2516)

The game is `update/pinball/pinterface`, a 32-bit ARM C++ program of Pedretti's
own. Its rules host is `plugins/pedretti/padrules_fh2.c`, around the same core.
The port (`tools/pedretti_emu/modes/ports/FH2.json`) covers 1.0 (the full
update) and 1.0.10 (the patch): a checksum of the program's names and their
addresses says which is which, and any other version is refused. The Default
Settings tab's edits do not change that checksum.

**How it gets in.** `mkfh2modes.py` puts the library, the modes and a stub
behind the program's end, and the first init function goes to the stub. The
last 48 bytes say where each part is. Write does it to the game program it puts
in the patch, after the changed file checks and the default settings.

**How it runs.**

- The library finds the game's functions by name in the program's own symbols.
- Its clock is the program's `write()` calls: every line to the FAST board is
  one, and the switches are polled all the time. It takes over the program's
  own import slot for `write`, because 1.0.10's compiler folded the serial
  class's function into its callers.
- A mode's coil is a one-pulse `TL:` line. Only the knocker is offered: the
  others move a ball, Rudy or a bumper, and `DL:` lines are the kickers.
- A lamp's number on the board is its number in the program less one. Only
  lamps both versions have are offered.
- The title and the total use the game's own pop-up.
- Quiet hours (PAD-2545) go by the same `write()` calls: the game's `#XLVOL` line
  to its sound board is sent lower inside the hours, and the knocker's `TL:` line
  is not sent. The game draws no settings page, so the hours always hold.
- The kit's classic Funhouse is another program, with no modes.

**Not proven.** A mode's start sound is asked for through the game's own player,
but the rig has no way to hear it.

**Proving it without a machine.** `fh2_rig.py` with `fh2_preload.c` runs the
program under `qemu-arm` in a Debian armhf folder, with a made-up FAST board.
It is a test rig only: the kit's PinSound board has its own Linux, which is in
none of the updates, so the Emulate tab cannot run this game.
