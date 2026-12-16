# PAD-2148: Spike 3 multi-boot extras

Phase 3 of the parity survey: give the Spike 3 multi-boot card
(`tools/spike3_emu/mks3multi.py`, backend `S3` in
`pinball_decryptor/webui/multiboot_backend.py`) what the Stern Spike 2 card has,
or record why it can't.

## The card, for reference

Image 0's card. Its games partition (p6, LUKS2 over ext4) holds every image's
games tree in `/games/pad/imgN`, plus the menu (`s3select`, `padselect.sh`,
`images.conf`, `media/`, `build.json`). The hook binds the chosen tree over
`/games` and runs its game. The boot partition and rootfs are image 0's.

## Feature by feature

| Spike 2 feature | Spike 3 | How / why |
|---|---|---|
| Update in place | done | `mks3multi.py update`: matches each image to a tree on the card by its recorded source file and stamp (kept / renamed) or by slot and title (synced file by file); removes trees nothing claims; rewrites the menu. `--dry-run` prints the `update-*` rows the tab already reads, without root. |
| Validator bypass | not needed | Each image's `/spk/index/<title>-<ver>.sidx` lists only its own title's folder (Fallout LE 0.82: 2,918 entries, all `fallout_le/`), and the hook binds that image's tree over `/games`, so each image passes the game's own check as on its own card. |
| Recover images | done | `mks3multi.py extract`: each image copied out as a card of its own (the card copied, its games partition holding that image's tree alone at the top), named after the card it was built from. Boot and rootfs are the multi card's (image 0's): the card keeps no other. |
| Build from the SD card in the reader | done | The menu is inside the encrypted games partition, so the tab always reads the whole card (the menu-only choice is not offered), then loads it like any card file. |
| Own settings per image | done | `scores=N|name` in images.conf; the hook binds `/data/nv.own/<name>/<title>` over `/data/nv/<title>` before the game starts (first boot copies the shared store). The high-score tables (PAD-2088) still hand over into whichever store the image plays from. |
| Compact layout | done | `--layout store` on `plan` / `build` (the tab's Compact tick). After each tree is copied, a file with the same bytes, mode and owner as one already on the card becomes a hard link to it (`FileStore`), so it is stored once. `plan` estimates the saving from each card's `.sidx` (size + MD5 per file, no hashing) and prints the `image-size shared` / `image-size free` rows the size bar reads. `update` keeps the card's layout: a changed file is always written as a new file (never through a link), a shared file with the same bytes is left alone, and the new or synced trees are shared again afterwards. A removed tree is counted as freeing only its unshared files. |
| Machine volume | can't be | On Spike 2 this only sets how loud the *menu* plays (the game's MASTER VOLUME read from NVM, codeselect is read-only on NVM). The Spike 3 menu plays no sound at all (below), so there is nothing for it to follow. |
| Settings tile | not yet | The tile is the operator's colour correction, which the menu applies at boot by rewriting the game program's drawing shaders (codeselect `colour.c`, `--apply-color`, a 32-bit Spike 2 program). Rewriting a Spike 3 program's shaders (a 64-bit AArch64 PIE) is new work in PAD-2149, in Python at write time and not merged yet. Once it is, the same rewrite has to go into `colour.c` for the menu to do it on the machine. Until then `mks3multi` keeps `settings=off`. |
| Menu sound | can't be | The `s3` menu build has no sound output (`stubs_s3.c`: `audio_alsa_open` returns NULL). On a Spike 3 machine the TAS5711 amplifier (I2C 0x1b on `/dev/i2c-10`) is powered up only by the game's own start-up sequence, and no ALSA card for the machine is known. Replaying the game's amp writes from the menu, unchecked on a real amp, risks the speakers; the emulator's amp is a model, so it can't prove it. |

Every feature marked done works on every Spike 3 title: none of them depends
on what a title's port carries (the trees, `.sidx` files and `/data/nv/<title>`
stores are the same shape on all eleven cards measured).

## Inspect

`mks3multi.py inspect --card X [--json] [--media-out D]` reads the card with
PAD's own decryptor (no root) and prints the object `form_from_inspect` /
`rows_from_inspect` / `trees_from_inspect` read. Before this ticket the tab's
Load card on a Spike 3 card ran an `inspect` the tool did not have.

`build.json` (new, in `/games/pad`) records per image the source path, its
stamp (`treesync.source_stamp`), title, version, file count and tree bytes.
Cards built before it load with `trees.recorded` false: the tab then offers a
fresh build, not an update.

## Proof

Rig (Spike 3 emulator, hidden, muted), real Pokemon LE 0.82, LE 0.88, Pro 0.88 and Pro 0.87
cards:

- Build, plain and compact: three images on one card; `inspect` reads back titles, versions,
  sources and the own store.
- Update in place: Pro 0.88 swapped for Pro 0.87 on the compact card, synced through the
  shared files; `verify` then finds every image IDENTICAL to its source card.
- Own settings: the menu boots image 1 with its own store bound (a copy of the shared one);
  image 0 keeps the shared store.
- Recover: Pro 0.87 copied out of the compact card in 200 s. Its games tree has no
  difference from the stock Pro 0.87 card. The first try kept 363 hard links the stock card
  does not have (duplicates inside the one tree the compact layout had merged); recovery now
  gives each its own copy again (183 copies on this card), so the recovered card is laid out
  like the stock one. It boots as a plain card and plays its game for the full 150 s run.
