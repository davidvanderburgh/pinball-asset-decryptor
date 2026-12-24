# PAD-2332: a Chicago Gaming build is updated in place

Every Chicago Gaming build used to copy the whole card (8 to 16 GB) and
re-pack it. Now a second build onto the app's own untouched build writes only
what changed, as Stern Spike 2 has since PAD-1765. The question asked and the
rules for "untouched" are the shared ones in `core/build_record.py`.

## How it works

- `plugins/cgc/mapped_edit.py` maps the game partition's filesystem inside
  `emmc.img` inside the installer's data partition (or straight on the card,
  for the direct cards of PAD-2220).
- Only the filesystem's bookkeeping blocks are read into sparse stand-in
  files. `e2fsck` and `debugfs` run there, with a clock taken from the card,
  so the same edits always give the same bytes.
- The result is a list of changed ranges. A whole build is the original's
  copy plus that list. An update puts the original's bytes back where the last
  build wrote and this one does not, then writes the ranges that are new.
- So an update starts from the original's bookkeeping every time. It is not a
  patch on a patch, and equals a build from scratch byte for byte.
- `<out>.pad-build.json` holds the ranges and their digests. It is marked
  unfinished while a build writes. An unfinished one, a changed output, a
  changed original or changed build rules mean a whole build.
- An `emmc.img` with holes cannot be mapped. That card is built the old way.

## Speed

- The stand-ins live in WSL's own `/var/tmp`, reached from Windows through
  `\\wsl.localhost`. debugfs writing a 230 MB sound bank through `/mnt/c` took
  24 to 40 s. With no room or no share they go in the app's temporary folder.
- The card is read and the stand-ins are written side by side (4 writers).
- Unchanged project files are found by the project's hash cache.
- A Pulp Fiction bank whose edited sounds are the same as last time is not
  rebuilt (`.bank_builds.json` in the project).
- Tried and dropped: reading the whole filesystem ahead in the background. It
  made no measurable difference.

Measured with one changed sound, original and output on the same hard disk,
both dropped from the file cache first for the updates:

| Card | Before (every build) | Whole build now | Update |
|---|---|---|---|
| Pulp Fiction (16 GB) | 643 s | 191 s | 20 s |
| Medieval Madness (8 GB) | 298 s | 168 to 245 s | 38 s |

The Medieval Madness times were taken with a game holding the PC's CPU at 100%,
so they are high. Its steps are the same as Pulp Fiction's with less to write.
On a PC that busy, or with a backup running on the same disk, an update can take
minutes: a Pulp Fiction one with 385 MB to write took 177 s.

## Proven

- Pulp Fiction and Medieval Madness: the updated image and a from-scratch build
  of the same project have the same sha256, whole card.
- Every file, mode and owner on both partitions matches the card the old code
  builds. The one difference is a Pulp Fiction bank whose sound was put back to
  stock: it is packed again, and all 465 sounds in it decode the same.
- Both updated cards boot in the emulator, take coins and serve a ball.

## Found on the way

- `wsl.exe -- bash -c '...; echo $?'` always prints 0: an outer shell expands
  it first. The e2fsck checks never failed on Windows, and Medieval Madness's
  card was never tidied. `core.executor.run_code` returns the real code. The
  same trap made emptying a share in `core/share_build.py` always fail.
- A file too big for the card's free space shipped cut short with "Done". It
  is refused now.
- A Pulp Fiction sound put back to stock stayed changed in its bank.
