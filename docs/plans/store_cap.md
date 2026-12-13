# The card store keeps only recently booted cards (PAD-2082)

David's ticket, 2026-12-13: the app's three disk files on C: (pad-cards.vhdx, runtime ext4.vhdx, pad-data.vhdx) must
total under 100 GB, while boots stay fast for the games he actually plays.

Measured that day: pad-cards.vhdx was a 269 GB file. Its XFS held 263 GB: 69 Spike 2 library cards (344 GB counted
per file, shared blocks counted again), 27 Spike 3 trees (119 GB) and a 16 GB card cache under its own 25 GB cap.
The runtime disk held 18 GB, pad-data 18 GB. Most of the library and the trees were never booted.

## What changed

- **One cap over the whole store.** The library, the card cache and the Spike 3 trees share one cap, 40 GB by
  default. `PAD_STORE_MAX_GB` overrides it; `cardmount.sh --cache-limit N` or `cardstore.ps1 cap -CapGB N` saves it
  in `/mnt/wsl/cards/.limit_gb`. It counts what the store's disk really uses (df, shared blocks once), so it bounds
  the vhdx. Machines without the store (every user) keep their cache and its limits as before.
- **Least recently booted out first.** `cache_make_room` and `cache_prune` take library cards and Spike 3 trees the
  way they take cache entries. Dead items go first: a tree whose image was rebuilt, or deleted from a scratch
  folder. A library card's last boot is a stamp in `library/.used/` written by every boot, falling back to the
  file's access time (relatime) for boots before the stamps. A tree's is `.last_used` in it, touched by
  `s3store.py path` on each run.
- **Never the last copy, never one in use.** A library card is only evicted when its original is in the intake
  folder (or its `older versions`) with the same size and date. A tree is only evicted when its image is where it
  was built from, unchanged. Otherwise the item is `lost` and stays until deleted by hand. A card's drive being
  away (`unreachable`) keeps it too. Mounted cards and trees, and trees being built, are skipped.
- **Fill takes nothing new.** `precache.sh` (what `cardstore.ps1 fill` runs) now counts what of the intake is on the
  store and evicts to the cap (`cardmount.sh --cache-fit`). A card off the store boots from D: and is copied into
  the cache on its first boot, fast from the second. `precache.sh --take` is the old take-everything, then a fit.
- **Spike 3.** `s3store.py list` shows the trees by last use with their state. A new tree runs `--cache-fit --keep
  s3:<id>` after its build. A tree evicted is rebuilt on its next Start (minutes, needs the OTP key).
- **Shrinking the file.** The store is mounted with `discard`, so freed blocks are trimmed at once; the vhdx file
  only shrinks at a compaction (padcompact.ps1, weekly at 04:00, needs Administrator and an idle WSL).
- **Manage disk space** lists each library card and Spike 3 tree on the store as its own row ("Stern Spike 2 / 3
  on the card store"), with last boot and a note on dead and last-copy items, and the card disk tile says how much
  of the cap is used.

## Decisions

- 40 GB: two or three Spike 2 cards (≈7 GB each compact) plus the Spike 3 tree in play and the cache's recent
  custom builds. Anything older boots from D: once and comes back.
- The keep-days pass of `cardstore.ps1 prune` still applies to cache entries only; the store items go by the cap.
- The automatic clean-up (space_keeper) and the Emulate Card cache window still see only cache entries.

## Proof

See the ticket's report: the real store fitted to its cap, a card off the store booted from D: and then from the
store, and the three vhdx sizes before and after.

## Measured on David's PC (2026-12-13)

- Before: pad-cards.vhdx 256.4 GB, pad-data.vhdx 18.1 GB, runtime ext4.vhdx 26.5 GB (about 301 GB).
- `cardmount.sh --cache-fit`: 87 items evicted, store 259 GB -> 39 GB used.
- Compacted with the app's own give-back (card store only, unattached virtdisk compact, no admin, no
  `wsl --shutdown`): pad-cards.vhdx 256.4 GB -> 38.8 GB. The three files now total about 83 GB.
- Deadpool Pro 1.16.0, evicted by the fit: first boot 55 s (copy from D: then boot, the copy lands in
  `cardcache/`), second boot 23 s from the store. `bootcheck.sh` turns the cache off by default, so a
  proof of this path needs `PAD_CARD_CACHE=1`.
