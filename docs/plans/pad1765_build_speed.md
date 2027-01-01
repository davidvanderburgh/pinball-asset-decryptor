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

## The staging of an unchanged build now (PAD-2275)

The 1 min 1 s in the table is also out of date: earlier tickets had brought it
to about 37 s. What was left was mostly answers worked out from the same bytes
every time. They are now kept under the checksum of the bytes and of the code
that reads them (`plugins/stern/kept_staging.py`): the staged bank's derived
table, the sound descriptors, the codec check and the place of the program's
sound request table. A changed card, sound or app version has another key and
is worked out again. A damaged kept file is ignored. Only the derived table
lives in the project (`.write_cache/grown_derive.bin`), so it goes with it.

Measured on a copy of the Heisei project, 22 modes, nothing changed, 32 GB:

| Part | Before | After |
|---|---|---|
| From the start until the sound banks are in place | 36.8 s | 21.7 s |
| Whole build, updating the last card | 109.2 s, 127.8 s | 98.4 s, 94.6 s |
| Whole build, card made afresh | 174.7 s, 174.3 s | 175.0 s |

A card made afresh gains nothing you can see in the total: copying it takes
most of that time and varies more from run to run than the saving. The build
after a change of app version works everything out again (176.1 s).

Of the 21.7 s, reading the card is 2.9 s, making the music loops 2.9 s, staging
the bank 0.6 s, and copying the kept banks and writing their tables 5.2 s.

The games partition is byte for byte the same with and without the kept
answers. The cards differ only in a few blocks of the system partition, as two
builds in a row of the same code do. The card also booted in the emulator, and
two of its modes played their own music.

Left alone on purpose: the sound parameter integrity check (3.9 s) runs on
every build, as the last guard. The biggest repeat left is not staging: the
operator menu and program text scans, 7.5 s (`menu_settings.py`).

### Other platforms

Only work that depends on the original alone, and is thrown away after the
Write, could be kept. "Again" is with the file already in the system's cache.

| Platform | That work | Time | Kept? |
|---|---|---|---|
| Stern Spike 2 | The four answers above | about 15 s | Yes |
| Stern Spike 3 | Unlock and open the games volume | 1.6 s, again 0.1 s | Nothing to skip |
| Stern Spike 1 | Find the sounds and read their directory | 16.5 s off a cold hard disk, again 0.1 s | Nothing to skip: the Write has just copied the card, so it is in the cache |
| Stern SAM | Read the ROM | 1.3 s, again 0.03 s | Nothing to skip |
| Chicago Gaming | Copy the 3.6 GB partition out | 55 s cold, again 1.1 s | No: gigabytes per card to save a file copy |
| Barrels of Fun | Decrypt and unpack the update | 37 s for Dune on an idle PC | Yes, since PAD-2409: see the end of this page |
| Jersey Jack | Unpack the game partition | 46 to 73 s on an idle drive | Yes, since PAD-2328: see the end of this page |
| Dutch Pinball, Pinball Brothers | None: the original is repacked straight into the output | not timed | Nothing to skip |
| American Pinball, Spooky | None | not timed | Nothing to skip |
| Pedretti | One pass over the update | not timed, no update file at hand | No |

## The modes step of a build now (PAD-2277)

The modes step makes the card's `mode.so`, every mode's screens and clips, the
random clips and the co-op pictures. It did most of that again on every build.
Now each piece is kept under what it is made from, and only pieces whose
inputs moved are made.

Measured on a Godzilla project with 25 code modes, 159 random clips and the
co-op games. Old and new code made the same files in each row compared.

| Modes step | Before | Now |
|---|---|---|
| Nothing changed | 13.6 s | 3.4 s |
| One edited mode (its blocks or C file) | 83 s | 6.2 s |
| One edited picture or clip of a mode | about 14 s | 3.1 s |
| One changed random clip | about 14 s | 4.7 s |
| `mode.so` alone, nothing kept | 59 s | 21 s |

- **Code modes.** `build_mode.sh` compiled every mode twice, one after another,
  whenever any of them changed. Now each file is compiled once, up to 8 at a
  time. With `-k` its object is kept under the file as the preprocessor hands
  it over, the flags and the compiler. The linked object is the same bytes a
  single gcc command makes. Try it uses the same kept objects.
- **Pictures.** An encoded picture is kept by its pixels, in the temp folder,
  512 MB at most.
- **The clip bank.** All new clips go into a scene in one edit. Before, the
  scene was read and rebuilt once per clip.
- **The game program.** What a build looks up in it is kept by the program and
  the code that looks.

`PAD_CODE_CACHE=0` compiles every time, and `PAD_STERN_AUDIO_CACHE=0` keeps no
pictures and no answers from the program.

### Other platforms

| Platform | Its modes step when nothing changed | Change |
|---|---|---|
| Stern Spike 3 | Same screens, clips and compile code as Spike 2 | Gets all of the above. Compiling six sample modes for its 64-bit CPU after editing one: 21.8 s before, 0.8 s now, same bytes |
| Stern Spike 1 | 1.5 s (4 s with gcc) | None needed |
| Chicago Gaming | about 3 s, one compile | None needed |
| Jersey Jack, Pinball Brothers | Already skips a mode that has not changed | None needed |
| Spooky | Already keeps its video modes, clips and sounds; the older games' code is written without a compiler | None needed |
| American Pinball, Barrels of Fun, Dutch Pinball | The Write has no modes step | None |

## A fresh Spike 2 card now (PAD-2327)

A first build, or one the update path cannot take, copies the whole stock card
and then puts every edit in. Heisei (22 modes, a 32 GB card), on the C: drive:

| Build | Before | After |
|---|---|---|
| Fresh card, one run straight after the other on a worn drive | 195 s | 132 s |
| Fresh card, rested drive | 160 s | 87 s |
| First build after an app update, card updated in place | 78 s | 52 s |

The spread is the drive. It was 97% full, and after a few 17 GB builds in a
row its fast part is used up. Compare runs made close together, or let the
drive rest between them. The 87 s is one run.

What changed:

- **The copy goes around the file cache.** `core/sparse_card.py` reads and
  writes with Windows' own caching off, several pieces at once, and skips the
  holes as before. The large new files go onto the card the same way
  (`direct_put`). A drive that refuses this gets the old copy.
  `PAD_COPY_DIRECT=0` always uses the old copy.
- **The card grows while the edits are made.** The thread that copies the card
  also grows its games partition. A build that fails or is stopped now stops
  its copy at once.
- **The system partition's disk tools run on a local copy.** They made
  thousands of small reads over the slow bridge between Windows and Linux.
  Now the partition is copied to the Linux disk, changed and checked there,
  and only the pieces that changed are written back. Every check stayed.
- **Files no longer wait for each other.** Sound banks are written while the
  next one is made, and clips and digests are read a few at a time
  (`core/side_by_side.py`).
- **A Wi-Fi setting that cannot work is refused before the copy starts.**

The card is the same: old and new code gave the same bytes in the games
partition. In the system partition five 4 KB blocks differ, all clock times
and random ids, and two builds by the same code differ in the same five.

### Other platforms

Stern Spike 3 already copies only the used parts of its card, and this ticket did
not change or time any other platform's build.

## The first encode of the sound banks now (PAD-2451)

The first build of a Spike 2 project with music modes encodes every sound bank
through the game's own codec in the emulator. Later builds keep the banks.

Measured on 46 made-up banks (three 40 s stereo songs and four 3 s mono sounds
each, 1024 MB in all) on the same 16-core PC. Every bank came out the same
bytes, old code and new.

| 46 banks, nothing kept | Time |
|---|---|
| Before | 1183 s (19.7 min) |
| Now | 222 s (3.7 min) |
| Now, with the PC about 40% busy with other work | 278 s (4.6 min) |

A real 47 minute build was not timed again. Its banks average 25 MB, these 22 MB.

- **The walk stops where the bank ends.** After a bank's last sound the
  emulator ran on through four million empty words, three times a bank.
- **Many blocks to one emulator run.** The codec works in blocks of 200
  samples. Each was its own run with a trip into Python per sample. A small
  loop beside the codec (`spike2/batch.py`) now does up to 256 blocks a run,
  both for finding the keystream and for decoding a sound to check it.
- **The old way is still there.** The first block of every batch is done both
  ways and compared. Anything unexpected sends the blocks the old way.
- **Kept encodes stay.** The cache keys are carried over from v2.69.0, so the
  update encodes nothing again.

Old and new were also compared sound by sound on eleven games' cards, mono,
stereo and multi-band. All 61 stock cards on hand have room for the loop.

### Other platforms

Spike 2 only. A Spike 3 Write has no bank encode through the firmware.

## The unpacked Jersey Jack game (PAD-2328)

A Jersey Jack ISO holds the game's disk as a compressed Clonezilla image, and
every build unpacked all of it first. Now one unpacked copy per game stays in
the app's Linux, at `/var/tmp/jjp_<game>/sda3.raw`. The emulator, Extract,
Write, the Modes builder and the multi-boot builder all use the same copy.

Measured on one PC with Wonka, one run each:

| Build | Nothing kept | Game kept |
|---|---|---|
| Modes build | 159 s | 137 s |
| Write (sound and picture changes) | 207 s | 124 s |

The unpack step of Write went from 69 s to 10 s.

What decides whether a kept copy is used (`tools/jjp_emu/jjpstore.py`):

- **It must come from this very ISO.** A note beside the copy (`sda3.id`)
  says which image it was unpacked from. A copy of another ISO with the same
  name is not used.
- **It must be untouched and whole.** A copy that changed since, or one a
  stopped run left half written, is not used.
- **A copy without a note is unpacked once more.** That is every copy made
  before PAD-2328.
- **Builds change their own copy,** never the kept one.

The kept games count under the 40 GB limit for unpacked games, the least
recently used going first. They used to be counted at their full 32 GB each,
although most of that is empty. Now they count what they really take, 5 to
10 GB. With little room left, nothing is kept and the build unpacks as before.

The result is the same. A Modes build from a kept game has the same 65,733
files, byte for byte, except the build time written in `padmodes/build.json`.
A Write differs in 28 bytes, all clock times in the disk's own bookkeeping.

On a Mac the kept games sit in a Docker volume, `jjp-decryptor-games` (PAD-2452).
Games not used for 30 days are dropped, and Settings has "Delete kept Jersey
Jack games…" to drop them all at once.

A Mac Write now also puts up to 32 changed files through its toolbox container
in one trip, and the ciphers run in numpy. Measured on a PC running the Mac's
Docker path, with a 17 GB test disk and 600 changed files (not timed on a Mac):

| Step | First build | With the kept game |
|---|---|---|
| Extract | 83 s | 22 s |
| Encrypt | 37 s | 51 s |
| Convert | 39 s | 48 s |
| Build ISO, with the Send record | 40 s | 52 s |

The old code took 213 s in Encrypt for 28 of those files. The two discs hold
the same bytes, owners and modes for those 28.

## The unpacked Barrels of Fun game (PAD-2409)

Extract and Write both started by decrypting and unpacking the whole update.
Now the unpacked game is kept, in the folder the Emulate tab runs its games
from, so any of the three saves the others the work.

On an idle PC, Dune takes 37 s to decrypt and unpack and 4 s to copy. On a
busy PC the first run took 110 to 315 s and a kept game 6 to 137 s, the slow
end being an Extract that copies straight to a folder on the Windows drive.

What decides whether a kept copy is used (`tools/bof_emu/bofstore.py`):

- **It must come from this very update.** A note beside the game (`.pad_id`)
  holds the size of the `.fun` and a checksum of its two ends.
- **It must be untouched and whole.** The note lists every file of the
  update. A copy where one changed is unpacked again.
- **The emulator's own files stay behind.** It writes settings and pictures
  beside the game it runs. They are not in the note, so no build gets them.
- **A copy without a note is unpacked once more.** That is every copy the
  emulator made before PAD-2409.

The kept games count under the same 40 GB limit as the others, which replaces
the emulator's old rule of two games. With little room left, nothing is kept.

A Write from a kept game gives the same update as one that unpacked it. Only
the version date differs, which the app moves on with every build.

Bon Jovi is left out: its update is a disk image, not an encrypted archive, so
there is nothing to decrypt or unpack first.

## The Barrels of Fun Write packs once (PAD-2730)

A Write used to rebuild the whole game program in a new file, pack it with one
core, then have gpg compress the packed file a second time. Now:

- **The program is changed where it lies** (`tools/bof_emu/splice.py`). Only
  the files that changed, and what has to move to make room, are written. The
  result is byte for byte the one the old way made.
- **One pass packs, encrypts and writes the update.** `pigz` packs on every
  core. Without it `gzip` does, which still beats the old way.
- **gpg no longer compresses.** The machine's `gpg` and updater read it the
  same.
- **The old update stays until the new one is whole.** It is written as
  `<name>.fun.part`, then moved into place, so the drive needs room for both.

One changed sound, kept game, Windows:

| Game | Before | After |
|---|---|---|
| Dune | 190 s | 26 s |
| Labyrinth | 275 s | 42 s |
| Winchester | not timed | 47 s |
| Dune without `pigz` | 190 s | 90 s |

Growing the first file in the program moves everything after it, and still
takes under 2 s.
