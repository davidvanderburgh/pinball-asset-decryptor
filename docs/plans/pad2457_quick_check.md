# PAD-2457: a card rewrite checks only what it wrote

A rewrite used to read the whole card twice: once to find what it already held
(PAD-1584) and once to verify it.  Now a chunk that was read back before, and
that nothing can have changed since, is not read at all.  "Check the whole card"
in the flash dialog (off each time it opens) reads everything.

## When a chunk is left unread

The code is `core/card_mark.py` and `CardRecord` in `core/rawdevice.py`.  All of
these must hold, or the chunk is read and compared as before:

* **The mark.** 48 bytes on the card that name this PC's record of it.  They go in
  the last empty sector before the first partition, or at byte 256 of sector 0
  when there is no such gap and that area is empty.  Any whole-card write by
  another tool removes the mark.  This app removes it before its first write and
  puts a new one on last, so a write that was killed leaves none.  It is never
  copied into an image or a backup.
* **The partition table** is the recorded one.
* **The partition's witness** is the recorded one.  For ext4: size, free counts,
  mount time, mount count, last full check, features and the group descriptors.
  For LUKS (Spike 3): its header and the encrypted bytes over the inner superblock.
  Left out: write time and kilobytes written, which a boot check moves on a card
  nobody changed.  Every Chicago Gaming image ships with a journal waiting to be
  replayed; that is recorded like the rest, and a mount or a replay moves it.
* **The chunk was read back or compared** when it was recorded.  "Skip verify"
  writes are not trusted.

Always read: the first 1 MB of each partition, FAT partitions, gaps, and any
filesystem the app does not know.

## Not caught

* A backup of a marked card, changed and written back by another tool.
* An older version of this app, on another PC, patching files on the card.

Both need "Check the whole card".

## Jersey Jack sticks

A stick is files, not a raw image.  `pad-stick.json` on it lists each file's size,
time and the hash of what it was copied from.  Only changed files are copied.  The
stick is formatted as before when there is no list, no room, any doubt, the tick
is on, or the same ISO is written again (likely a retry of a stick that failed).

The game partition is 80 to 91 % of a real image and is compressed as one stream,
so editing a game changes nearly all of it.  The gain is for a menu change and for
a multi-game stick where one game changed.

## Timings

No SD card was attached.  These are real images on a stand-in card held to 30 MB/s
writing and 85 MB/s reading, with the image on an NVMe drive.

| Card | Edit | Before | After |
| --- | --- | --- | --- |
| Spike 2, Jurassic Park LE 1.16 (3.6 GB used) | 0.3 MB | 86.6 s | 3.1 s |
| | 8 MB clip | 87.0 s | 3.8 s |
| Spike 1, Game of Thrones LE 1.37 (1.3 GB used) | 0.3 MB | 31.0 s | 4.7 s |
| | 8 MB clip | 31.3 s | 6.1 s |
| Chicago Gaming, Cactus Canyon 1.1.7 (2.2 GB) | 0.3 MB | 52.8 s | 2.4 s |
| | 8 MB clip | 53.1 s | 3.2 s |

The image itself is still read and hashed, about 2 GB/s here, so a 57 GB Spike 3
image takes about 30 s at best, and an image on a spinning disk takes as long as
that disk needs to read it.
