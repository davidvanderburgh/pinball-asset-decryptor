# Williams Pinball 2000 (`pinball2000`): Architecture

> Revenge From Mars and Star Wars Episode I (1999). The plugin reads and writes the **sounds**, from dumps of the sound board's three chips (PAD-2571). The pictures, films and words sit in the CPU board's own ROMs, in formats nothing here reads.

- **Plugin dir:** [`pinball_decryptor/plugins/pinball2000/`](../../pinball_decryptor/plugins/pinball2000/)
- **Tests:** [`tests/test_pad2571_pinball2000.py`](../../tests/test_pad2571_pinball2000.py), on made-up chips

| Module | What it does |
|---|---|
| `dcs95.py` | The sound format: decoder and encoder |
| `chips.py` | Which chip is which, the index of sounds, replacing one, the sums |
| `sound_lists.py` | Where the sounds of U109 and U110 start, for use without the flash |
| `pipeline.py` | Extract, Write, Revert |
| `manufacturer.py` | The maker's entry in the app |

## The chips

The sound board (DCS2, an ADSP-2105 family DSP) sees one space of bytes:

| At | Chip | Size |
|---|---|---|
| `0x000000` | 28F800 flash (U100 on the sound board) | 1 MB |
| `0x400000` | U109 | 4 MB |
| `0x800000` | U110 | 4 MB |

Dumps hold 16-bit words, low byte first as a rule. `chips.identify` tries both orders, and Write gives back the order it got.

The flash has the DSP program, the index and some sounds (175 in Revenge From Mars). A game update rewrites it. U109 and U110 are mask ROMs.

**Index.** At `0x10040` in the flash: a 24-bit address of the track table (`0x10048`), then the number of tracks in the two bytes at `0x10046`. A track is a small program of timed steps; step `0x01` plays a sound and carries its 24-bit address. `track_addresses` walks them all. Without the flash the offsets come from `sound_lists.py`.

**Sums.** At power-up the board adds up the even bytes and the odd bytes of each chip and compares them with values kept in the flash. `chips.replace` spends the last two bytes of a sound's own place on keeping both sums as they were, so nothing outside the sound changes.

## The sound format

Mono, 31250 Hz, frames of 240 samples. A stream is a 16-bit frame count, a header with the type and base level of each of 16 bands, then the frames as a bit stream: per band a step size, and the spectrum's values in one of six codebooks or as plain integers. The format was worked out by Michael J Roberts in [DCSExplorer](https://github.com/mjrgh/DCSExplorer); its licence is at the top of `dcs95.py`.

`dcs95.encode(pcm, frames, room)` packs any audio into at most `room` bytes and exactly `frames` frames. It sets the noise of each band by what can be heard under the sound, then finds the one price per bit for which the whole sound fits. The room is the size of the sound being replaced.

Some sounds of later game updates name more frames than they have data for. `decode_part` stops at the first frame that can't be, leaves the rest silent and says how many frames were good. The sound's place ends with its last good frame, so a replacement never reaches into the next sound.

## Write

1. The WAVs whose MD5 differs from the extract's are the changed ones.
2. Each is resampled, cut or filled to the original's length and matched to its loudness.
3. It is packed and put in place, over several processes.
4. The output is the input zip with those chips replaced. From loose dumps it is a new zip of the chips.

A damaged pair of Revenge From Mars dumps (CRC32 `a20b2abb`, `095abec9`) goes around; it is refused by name.

## The emulator

A game update is a set of files named `pin2000_<50069 or 50070>_<version>_<part>.rom`. `chips.game_update` finds the newest whole one (`bootdata`, `im_flsh0`, `game`, `symbols`). Its `sf` part is a sound flash, used instead of an older one in the same zip.

The sound board's DSP boots from the flash. Without it the game runs and is silent, and the emulator only writes a warning. The set the Nucore emulator used (`swe1_14f`) has no flash: its `swe1_14f.cpu` is an update's four program parts, without `sf`. `machine.no_flash` spots such a set, and the tab says so.

`machine.cut_text` names game chips (U100 to U107) that were read as half their size.

`tools/p2k_emu` runs a whole machine from its chip dumps in the app's Linux. Its [README](../../tools/p2k_emu/README.md) says how. The Emulate tab is `webui/tabs/emulate_pinball2000.py`.

`machine.lay_out` finds the sound chips by their contents and the game chips (U100 to U107) by the number in their file names.
