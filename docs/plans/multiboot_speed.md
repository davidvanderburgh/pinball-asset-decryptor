# PAD-2329: multi-boot build and update in minutes

A two-image Spike 2 card took 15 min to build (11 compact) and 14 min to update to a new Stern release
(6.5 compact, `pad1585_own_update.md`). Goal: build under 6 min, update under 3.

## Where the time went

- **Free space was copied.** A King Kong LE games partition is 14.5 GB and its filesystem uses 4.8 GB.
- **The same data was read again and again**: hashed file by file, copied whole, read back whole, then hashed
  file by file once more, for each image.
- **An update that moved image 1 to a new release built the whole card again**, though only 32 of 1341 files
  (1.36 of 4.15 GB) differ between King Kong LE 1.00 and 1.01.

## What changed

- `core/used_copy.py` (shared by every maker): works out which blocks an ext filesystem uses, copies those in disk
  order, and in the same pass takes a digest of every 8 MiB piece and the sha256 of every file. Four reads are under
  way at once. A filesystem not cleanly unmounted is copied whole.
- `mkmulticard.py build` copies each games partition that way and leaves `<card>.pN.used.json` (the pieces and their
  digests) where `<card>.pN.md5` used to be for p3 and p7 up. p2 keeps its `.p2.md5`.
- `verify` drops the page cache, reads the card's used blocks off the disk once, and holds them to those digests and
  the files' hashes to `trees.json`. It is a full read-back, not a sample. Cards with the old sidecars are checked
  as before.
- `mkmulticard.py update` carries a new release's system partitions into the card (`carry_system`) and writes only the
  files that differ. p2 is backed up first, and an update stopped at any step is finished by running it again. On a
  normal card the new release must have the same partition table; if it does not, the app builds a new card beside
  the old one, as it used to for every new release.
- An update that first mixes game versions on a card asks before it goes ahead, as a build does.

An app from before this change that checks a card built after it can report a difference in free space.

## Measured

King Kong LE, two images, 2026-12-23. Sources and cards on this PC's SSD, read from WSL, file cache emptied and no
stored hashes before each run. Build is [modded 1.00, Stern 1.01]. Update is [1.00, 1.00] to [modded 1.01, Stern 1.01].

| | Old tool | New tool |
|---|---|---|
| Normal card: plan | 2 s | 3 s |
| Normal card: build | 326 s | 87 s |
| Normal card: verify | 384 s | 28 s |
| **Normal card, all** | **11.9 min** | **2.0 min** |
| Compact card: plan | 77 s | 21 s |
| Compact card: build | 227 s | 57 s |
| Compact card: verify | 94 s | 37 s |
| **Compact card, all** | **6.6 min** | **1.9 min** |
| Update, normal card, with its check | a new card: as above | 1.9 min |
| Update, compact card, with its check | a new card: as above | 1.7 min |

The cards David keeps are on D:, a spinning disk that other jobs shared all day, so there is no clean time
for the new tool there. The old tool's build alone took 831 s on it. The new one reads and writes about 9.6 GB
instead of about 29 GB each way.

The app's update also makes the modded image before the card is touched. Copying the stock image for that takes 9 s on
the SSD. Writing the mod's own files into it comes on top and depends on the mod; it was not timed here.

`mkmulticard.py selftest` (as root, about 4 min) holds a card updated in place to a fresh build of
the same images, and stops the update after every step.

## Not done here

The one-game card writer is unchanged.

## Spike 3 and Jersey Jack (PAD-2408)

**Spike 3** (`mks3multi.py`) works the same way now: it copies only the used blocks, keeps the contents of every
file on record (`/games/pad/hashes.json`), checks the card against that record, and updates it in place. A stopped
update carries on when it is run again. My machines > Update works on a Spike 3 multi-boot card.

Measured with real Pokemon LE and Pro 0.88 cards on the Windows drive, on a PC that other jobs were using too:

| | Before | After |
|---|---|---|
| Build | 854 s | 224 s |
| Verify | 2 s (did not read the games) | 131 s (reads every file and the system) |
| **Build and check** | **856 s** | **355 s** |
| Change the menu only | 7.1 s | 4.1 s |

PAD-2458 made both quicker. The same two cards on the same PC, old and new tool in turns, two rounds, the files
cleared from Windows' memory before each step:

| | Before | After |
|---|---|---|
| Build | 156 s, 182 s | 57 s, 72 s |
| Check | 33 s, 41 s | 4 s, 4 s |
| **Build and check** | **189 s, 223 s** | **61 s, 75 s** |

The PC was less busy than for the table above, so compare within one table only. Three things did it:

- Windows itself reads, writes and hashes the card (`tools/spike3_emu/winbytes.py`). WSL's share of the drive was the
  limit, and more threads on it did not help.
- The finished card is read back on the Linux side while it is being copied out, and the other games' cards are
  fetched while the build does something else.
- The check compares the card with what the build wrote, instead of every file through the encryption. It still reads
  every byte that was written. A card changed since is checked file by file.

A two-game card taken from LE 0.82 and Pro 0.87 to 0.88 took 42 to 48 s with the cards on a Linux disk (6.8 GB
written). The LE and Pro 0.88 game files on it were then the same as on Stern's own cards.

**Jersey Jack** (`mkjjpmulti.py`) makes a Clonezilla install ISO, where the games are packed and split into pieces.
Changing one game used to mean a new ISO; since PAD-2454 the finished ISO is changed in place (below). The check is quicker: the build records the sha256 of
every piece, and the check reads the pieces against it instead of unpacking the games. On a made-up 5.4 GB ISO it
went from 49.6 s to 4.4 s; the build time is about the same.
