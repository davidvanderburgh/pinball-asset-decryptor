# PAD-1765: an isolated change should not cost a whole build

The case: the Godzilla "HEISEI v1.99D + daveyvandy modes" project (14 code
modes, 6 music modes, 159 random-clip sets), built from the 13.29 GB stock
Heisei card for a 32 GB SD card. One video mode is added, and the build took
27 minutes.

## Where the time went

Measured with the app's own Write pipeline (`SternWritePipeline`) on a copy
of the project, same options as the Write tab (32 GB).

| Phase | Before, one mode changed | After, one mode added | After, nothing changed |
|---|---|---|---|
| Read the card, stage sounds and banks | 1 min 0 s | 1 min 2 s | 1 min 1 s |
| Sound banks (31 files, about 40 MB each) | 21 min 51 s | 3 min 0 s | 1 min 6 s |
| Long sounds appended to image.bin, final decode check | 2 min 24 s | 3 s | 3 s |
| Modes (mode.so, clips, random clips) | 42 s | 41 s | 48 s |
| SD-validation manifest | 9 s | 10 s | 10 s |
| Grow to 32 GB, copy the files on, finish | 1 min 27 s | 1 min 44 s | 1 min 53 s |
| **Whole build** | **27 min 38 s** | **6 min 40 s** | **5 min 1 s** |

One mode taken out is the costlier direction: its sounds leave six banks and
the long sounds appended to image.bin change their record numbers, 9 min 48 s.
A mode that is new to the project (never built before) pays the same two
minutes for the appended sounds on top of the 6 min 40 s.

## Why every bank was encoded for one mode

PAD-1736 kept each finished bank for the next build, but under a key of
everything the encode read, the whole staged `image.bin` and the bank's number
among it. One mode more changes all three things at once:

1. `image.bin` grows at its end, so every key changed.
2. The stock record each new sound is copied from (its host) was chosen
   afresh, longest first over every mode's sounds: one mode more moved the
   hosts of 43 other files.
3. The sounds that share a bank were packed afresh, biggest first: 14 banks
   changed their members.

## What changed

- `bank_reuse.py`: a bank is kept under what it is made of (its staged bytes,
  placements, each sound's file, loop, gain and level reference, the rows it
  reads). A kept bank on a changed card is derived again on this build's
  `image.bin` in the firmware emulator, the same check every encode ends
  with, and used only when every record comes out as it was encoded.
- `.write_cache/sound_plan.json` in the project: the host each file got and
  the members of each bank, so the next build decides the same way. A new
  sound takes none of the hosts the last build gave other sounds, and goes
  into a bank this build already changed.
- The encoder's fingerprint no longer follows the folder the app runs from,
  and the SD card size and the previews folder are no longer part of any
  sound's key: picking 32 GB after a stock-size build, or building to
  another file name, encoded every sound again.
- Update in place across app versions: a build's record now carries
  `BUILD_UPDATE_RULES`, and any app version that goes by the same rules
  updates it. An update puts the last build's edits back to stock from the
  record's own ranges and works this build's out afresh, so nothing in it
  rests on the version that built the card. Records from before this carry no
  rules and are still only updated by the version that wrote them.

## What this does not change

Since PAD-2274 a build with modes is updated in place too: see
[pad2274_mode_update.md](pad2274_mode_update.md). As it stood here:

A build that carries modes is always made from the original (item 149: modes
change the system partition and the manifest's shape). Both builds in the
ticket carried modes, so the version gate was not what cost them the rebuild;
the sound banks were. The five minutes an unchanged build still takes are
reading the card, checking the kept banks, the modes' files, growing to 32 GB
and copying about 550 files on.

## The bank step of an unchanged build now (PAD-2276)

The 1 min 6 s in the table is out of date. When every input of a bank and the
build's `image.bin` have the checksums they had at the last check, the bank is
not derived again: it is copied out of the cache, its own checksum checked on
the way, with no firmware run to check it. Any other change goes the long way: a
changed `image.bin` or bank number derives the kept bank again, a changed
sound or staged bank encodes it.

What was left was reading: `image.bin`, the staged banks and the kept banks,
one after another. They are now read side by side (`bank_reuse._read_ahead`,
`_kept_files`). Measured on a copy of the Heisei project, 35 banks, nothing
changed, 32 GB, files already in the system's cache:

| Part | Before | After (two runs) |
|---|---|---|
| Checksums and copies of the kept banks | 9.9 s | 4.0 s, 3.9 s |
| Whole bank step | 18.5 s | 13.0 s, 11.9 s |

The first unchanged build straight after the full encode took 24.4 s before
the change. The rest of the step stages the banks, writes their tables and
resolves every sound id in them, which still runs on every build.

| Platform | Kept banks derived again on a Write? |
|---|---|
| Stern Spike 2 | No, when nothing changed (above) |
| Stern Spike 3 | Nothing to skip: its Write has no firmware derive or sound bank check |
| Other makers | Nothing to skip: only the Spike 2 code derives sound banks |
