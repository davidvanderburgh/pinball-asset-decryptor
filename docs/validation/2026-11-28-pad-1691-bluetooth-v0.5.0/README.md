# PAD-1691: spike-pinball-bluetooth v0.5.0 with the app (2026-11-28)

DoomWalrus666: "the update to V0.5.0 does not appear to work". The Plugins tab's **Update to v0.5.0** said
"The Bluetooth headphones archive holds 'adapters/rtl8761bu-init.sh', which is not a plain file at its top
level." The app took a release archive only as a flat list of files, and v0.5.0's Spike 2 archive keeps one file a
folder down. Its `radio-start.sh` runs it from there (`sh "$base/adapters/rtl8761bu-init.sh"`), so it has to be on
the card at `/usr/local/spikebt/adapters/rtl8761bu-init.sh`.

What changed in the app: a release's files may now sit one folder down (every part of the path still a plain
name, never `.`/`..`, never deeper, never a file and a folder of one name). The card build and **Put it on the
machine now** make that folder, write into it, compare it, and take it away when a later release has no such
folder or the plugin is switched off; the machine's probe lists one folder down (it used to call any folder in
the plugin's folder "something this app does not know"). v0.5.0 is now the tested release, its two archives
pinned.

## What changed in his release

| Archive | v0.4.4 -> v0.5.0 |
| --- | --- |
| armv7 (Spike 2) | added `btusb-init.sh` (the `btusb.ko` load radio-start.sh did inline, the same checks) and `adapters/rtl8761bu-init.sh`; `radio-start.sh` runs both, and retries a Bluetooth daemon that exits during start-up; `NOTICE.md` |
| arm64 (Spike 3) | `NOTICE.md` only |

`menu.so`, `spikebt` and `run-live.sh` are byte for byte v0.4.4's (sha256 `ddcc5eb8...`, `3667fd1c...`,
`77c394fc...`), so PAD-1647's in-game proof of v0.4.4 (docs/validation/2026-11-27-pad-1647-bluetooth-v0.4.4/:
the Bluetooth row, the menu, Search and connect on Godzilla Pro 1.16 and the Heisei card) is a proof of the same
bytes. Spike 3 has nothing new to place.

`adapters/rtl8761bu-init.sh` only acts on a TP-Link UB400 V2 (2357:0604, RTL8761BU ROM 1). It loads firmware
only when the controller still reports the stock version, and steps aside when it already reports `DFC6:D922`.
PAD's own Realtek driver (PAD-1685) lists 2357:0604 as Realtek and loads `rtl8761bu_fw.bin` +
`rtl8761bu_config.bin` at start-up, and those two files are the very linux-firmware blobs his docs pin (git blob
`1dc433ef...` and `91d3f440...`). So on a card from this app the stick arrives already loaded, and his script says
"firmware already loaded" and lets the launcher go on.

## The real v0.5.0 through the app

- `card_plugins.install(PLUGIN, 'v0.5.0')` from gitlab.com: installed, tested; the armv7 files include
  `adapters/rtl8761bu-init.sh` at 0755; the author's game lists were kept from the source tree.
- `install_from_files` with the three files downloaded by hand: installed as v0.5.0.

## Onto a machine, and onto a card (the PAD-1643 stand-in, `run.sh`, `boot.sh`, `make_card.py`, `proof.py`)

The PAD-1643 stand-in machine (the stock Godzilla Pro 1.16 card's system partition, run by its own busybox under
qemu, reached over its own dropbear by the app's own code), with a plugin store holding the real v0.5.0. **28 of
28** (`proof.txt`), among them:

- Put it on the machine now; the machine's card equals one the card-write path made, file for file (4520
  entries, bytes, mode, owner).
- `adapters/` is there, root's, its script 0755; every script `radio-start.sh` runs is where it looks; the
  machine's own shell runs the adapter script from there (no RTL8761BU: exit 0) and `btusb-init.sh` (declines on
  this PC's kernel, as v0.4.4's inline check did: "Unsupported kernel; Bluetooth unchanged").
- The author's own `SHA256SUMS` checks out on the machine: 11 files, `adapters/rtl8761bu-init.sh` among them.
- Put it on again changes nothing (the machine's own busybox lists the folder as the app expects).
- Take it off puts the card back exactly as it was; the filesystem is clean; the card inspector reads
  "spike-pinball-bluetooth v0.5.0, started with the game".

The proof's "only these changed" check now also allows PAD's Realtek adapter files, which a Spike 2 card has
carried since PAD-1685.
