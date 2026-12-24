# PAD-2274: a build with modes is updated in place

A second build of a Stern Spike 2 project that carries modes used to start
again from the original card. Now it updates the last build, as a build
without modes has since PAD-1765.

## How it works

- The build record (`<out>.pad-build.json`) keeps `modes` (their names) and
  every whole file the build put on the card. The next build compares that
  with what it would write now.
- A file that is the same stays. A changed file is copied over with the
  build's own clock. A file only the last build added, and this one does not
  want, comes off, with the folders made for it.
- The modes' runtime on the system partition is always installed again, but
  through a local copy of that partition (11 to 13 s, was 115 s). Whole
  builds gain the same.
- Remote access, Wi-Fi and the updater guard are skipped when the card
  already carries exactly what would be written.
- The project folder on the card keeps the pieces it already has.

A whole build is made instead when: the last mode is taken out and other edits
remain; the built card has no room for the new files; or the original, the card
size, the remote access or the build rules changed.

## Times

Godzilla, the Heisei project with 23 modes, 32 GB card, encodes cached unless
said. Taken on a PC that other sessions were using, so compare rows of one
state only.

| What changed | Update | Whole build, same state |
|---|---|---|
| (whole build before the system partition change) | - | 258 s and 282 s |
| nothing | 119 s | not measured |
| one sound | 120 s | 139 s |
| a clip and a sound | 150 s | 176 s |
| a clip | 248 s (PC loaded) | not measured |
| a sound made longer, its bank encoded again | 299 s (PC loaded, 86 s encoding) | not measured |
| a mode taken out | 483 s (PC loaded, 252 s encoding) | 284 s (encodes already cached) |

So one changed sound went from 258 s or more to 120 s. Most of that is the
system partition change, which a whole build gains too; the update itself saves
another 20 to 25 s. The "before" rows are this branch's earlier code: main could
not build this project from the original used here.

## Checked

- Updated card against a whole build of the same state, after one sound, after
  a mode was taken out, and after a clip and a sound: no difference in the games
  partition and one elsewhere each time. After the first and the last (which
  carries all the edits) it was looked into: a date inside `pad_modes.zip`,
  whose files are the same. File dates on the system partition differ too.
- `e2fsck -fn` clean on both partitions, every time.
- Emulator, on the updated card: boots, modes armed, a game starts, KUMONGA
  plays the changed intro clip and the changed sound. The mode taken out is not
  there.

## Other platforms

| Platform | Measured | Decision |
|---|---|---|
| Spike 3 | AC/DC, one sound: 40 s whole from a compact card, 18 s of it waiting for the copy. 246 s from an uncompacted 62 GB image on a spinning drive, 216 s of it copying. Since PAD-2333 an uncompacted card is copied by its used blocks too (9.6 of 62 GB): 56 and 65 s from a spinning drive onto the SSD, and 19 s against 18 s for the compact card with everything on the SSD. Reading and writing the same busy spinning drive: 110 to 200 s, 442 s before | Not ported: at most 18 s to save on a compact card |
| Chicago Gaming | Only the card copy (16 GB, Pulp Fiction): 64 s on the fast drive, 426 s from a busy spinning drive. No whole build was timed | Not ported: the copy is the most an update could save, and this Write keeps no build record to update from |
| Spike 1 | Not measured | Not ported: a plain copy of a small card, and no modes |
| JJP, Spooky, BoF, American, Pinball Brothers, Dutch | Not measured | Nothing to update: the Write makes a packed or encrypted file |
