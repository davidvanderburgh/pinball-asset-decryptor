# PAD-2175: Spike 3 cards with modes, score feed and co-op written on a Mac

## Why a Mac could not

A Spike 3 card's games partition is a LUKS2 volume (aes-xts-plain64, 512-byte sectors, a 32-byte
master key from the card's own keys). Every change to it (mode files, the hook link, grown scene
assets, the score feed and co-op files) went through `cryptsetup open` + a loop mount, i.e. the
Linux kernel's dm-crypt: in WSL on Windows, as root on Linux. A Mac has no dm-crypt, so PAD-2173
refused there (`spike3_host_refusal`, MAC_REFUSAL / MAC_NOTE).

## What PAD does now

The app opens the volume itself. `spike3_card.GamesVolume.from_luks` is a plaintext read/write
view of the volume from the key alone (XTS tweak = the 512-byte sector number from the start of
the data segment; another cipher raises NotImplementedError and the Write says so).

`ext4_grow._luks_local` (the "in-app route"):

1. Copy the volume's ext4 metadata blocks (`ext4_meta.metadata_runs`) decrypted into a sparse
   `fs.img` in a temp folder (`FSCTL_SET_SPARSE` on NTFS); zero chunks are skipped.
2. Run a bash script over it with e2fsprogs (`debugfs -w -z`, then `e2fsck -fy -z`), through the
   same executor as every other debugfs change (native on a Mac / Linux, WSL on Windows).
   `E2FSPROGS_FAKE_TIME` is the volume's own last superblock time, so times stay in the card's era.
3. e2fsck's log must match `_LOCAL_FSCK_OK`, else nothing is written and the card is untouched.
4. The blocks the two undo files name (`undo_blocks`, a port of `_LOCAL_PACKBACK`) are written
   back through the view, i.e. re-encrypted; big new files (>= 64 KB) are written straight through
   the view into the extents debugfs gave them (`_write_native_into`).

On it:

- `ext4_grow.run_on_luks_debugfs(card, offset, plan, luks, size)`: a `plan(reader, to_exec, z)`
  returns debugfs commands and the lines to say.
- `ext4_grow.grow_files` with `luks=` takes `_grow_files_luks` where `luks_userspace()` (a Mac,
  a Linux desktop; `PAD_LUKS_USERSPACE=1/0` forces it either way).
- `spike3_modes.install_plan` / `remove_plan`: the debugfs form of `install_body` /
  `remove_body` (same refusals: no game link, a multi-boot card, nothing kept to put back).

`spike3_host_refusal` is now always "" and the Mac notes are gone; Windows keeps dm-crypt in WSL
(it is quicker on a whole card), the in-app route is the Mac's and a Linux desktop's.

New files on the encrypted volume are 0644 by both routes (`LUKS_NEW_MODE`), like every stock file
there: before, dm-crypt's `cp` gave a Windows-drive source's 0755 and debugfs 0664.

## Proof

- `tests/test_pad2175_luks_userspace.py`: the XTS view against cryptsetup on a real Pokemon LE 0.88
  volume (both ways: our writes read by dm-crypt, dm-crypt's writes read by us), install / reinstall
  / remove / refusals / grow through the encryption, and the in-app route against dm-crypt on the
  same synthetic card (identical trees). The real-card and dm-crypt legs need root + cryptsetup
  (WSL as root) and `PAD_SPIKE3_REAL_CARD` (+ `PAD_SPIKE3_REAL_KEY`).
- Real Writes of Pokemon LE 0.88 with two modes, the score feed and co-op, once by dm-crypt (A) and
  once by the in-app route forced on Windows (B), opened with cryptsetup and compared:
  e2fsck clean on both; the same 868 files with the same tree (names, types, modes, owners, link
  targets, sizes); contents the same but `pad/padmode/pad_modes.zip`, whose members match (only the
  zip's build time differs). Against the stock card: `/games/game -> pad/padmode/padmode.sh`, the 11
  `pad/padmode` files (modes, port, mode.so, coop.cfg, scorefeed.cfg, buttons.cfg), and the Write's
  two new scene assets with the scene and the .sidx that list them. Dm-crypt 186 s, in-app 279 s.
- Remove: `spike3_modes.remove` on both cards (dm-crypt on A, the in-app route on B: 60 blocks
  written back, 50 s): A and B byte-identical (857 files, same tree and contents), `/games/game`
  back to `pokemon_le/game`, `/games/pad` gone, e2fsck clean.
- Emulator: card B (in-app route) into the Spike 3 store and booted on a rig slot, hidden and
  muted, with no mode files from the host: its hook started the game, the runtime read
  `/games/pad/padmode/game.port`, loaded ATOMIC BREATH and KAIJU RUSH, armed the score feed and
  co-op (CO-OP PLAY / TEAM PLAY on the start menu); in a game, Berry target left x2 started ATOMIC
  BREATH, two rear-ramp shots scored 2,250,000 and it ended on its 25 s clock.

## Cost

Decrypting the metadata is quick (the bulk XTS path: ~300 MB of Pokemon LE metadata in about a
second). The forced route on Windows took ~2 min per pass because WSL's debugfs and e2fsck read the
temp `fs.img` across the Windows-drive share; a Mac or a Linux desktop runs them on a local disk,
and Windows keeps dm-crypt.
