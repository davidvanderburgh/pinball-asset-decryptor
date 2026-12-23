# Working on a card while Extract is still running (PAD-2280)

The Replace tabs used to open on `.checksums.md5`, the last file an Extract
writes. Now they open as soon as the card's files are known. Files still to
come are rows marked "Waiting…", a replacement can be picked for any of them,
and Play on one moves its file to the front of the line. Writing still needs a
finished Extract.

## Extract times per maker (measured first, 2026-12-22, before any change)

One run each on a PC that other work was loading, so these are upper bounds.

| Maker | Card | Extract | Where the time goes |
|---|---|---|---|
| Spike 3 | Pokemon Pro 0.88 | 1186 s | reading the encrypted card, then sounds |
| Barrels of Fun | Winchester | over 19 min (stopped) | about 30 long music files, one at a time |
| Spike 2 | Deadpool Pro 1.16 | 665 s | sounds 303 s, music banks 227 s |
| Spike 1 | Primus 1.03 | 509 s | reading the card (see below) |
| Spike 2 | Godzilla Pro 1.17 | 348 s | sounds 180 s, videos 63 s |
| JJP | Dialed In 2.02 | 211 s | unpacking the ISO 132 s |
| SAM | AC/DC 1.68 LE | 76 s | sounds 58 s |
| Dutch Pinball | Alice's Adventures in Wonderland 1.05 | 55 s | copying out |
| Chicago Gaming | Attack from Mars 1.00 | 48 s | reading the card |
| Spooky | Texas Chainsaw 1.00 | 22 s | unpacking |
| American Pinball | Houdini 21.10.25 | 21 s | decrypting |
| Williams | Attack from Mars 1.13b | 21 s | pictures and sounds |
| Pinball Brothers | Alien | 13 s | unpacking |

The drive matters more than the maker. Primus takes 3.5 s once its card file is
in memory and minutes from a busy hard disk.

## Before and after

Whole Extract, v1.930.0 against this change:

| Card | Before | After | How |
|---|---|---|---|
| Winchester | 1058 s | 254 s | one pair; its music decodes about 50 times faster |
| Godzilla Pro 1.17 | 297 s | 194 s | one pair |
| Deadpool Pro 1.16 | 896 s | 746 s | one pair, busy disk |
| Dialed In 2.02 | 61.9 s | 60.4 s | mean of 3 alternating pairs, card file in memory |
| SAM Metallica 1.70 | 42.7 s | 42.3 s | mean of 4 alternating pairs, card file in memory |
| Fallout LE 0.83 | 143 and 183 s | 157 s | two runs before, one after, card file in memory |
| Primus 1.03 | 4.3 s | 4.4 s | mean of 12 alternating pairs, card file in memory |

The "one pair" rows show no slowdown, not an exact gain: load differed between
the two runs. What counts is when picking can start: in the app, Godzilla's
Audio tab listed all 2,560 sounds 4 s into the Extract with the card file in
memory. On a hard disk that other programs kept fully busy it took 440 s,
because the card's sound file has to be read first.

## How it works

- `core/extract_feed.py`: a pipeline tells an `ExtractFeed` which files it is
  going to write (`expect`, `plan`), when each has its final content
  (`landed`), and asks it what somebody wants next (`next_wanted`,
  `in_order`). A pipeline that never calls `begin` behaves as before.
- Each file is hashed as it lands and the baseline keeps that md5, so a file
  changed during the Extract still counts as changed.
- `webui/live_extract.py` is what the Audio, Video, Images and Text tabs share.
- `.extracting.json` in the folder marks a run that is on or did not finish.
  Write refuses such a folder. A run stopped before it changed anything puts
  the previous baseline and saved originals back.
- An elevated helper (card reader on Windows) relays its list to the app
  through `RelayFeed`.
- Makers whose names are only known late open their tabs when the checksums
  start. Williams and the classic ROM makers have no Replace tabs.

## Things to keep

- `landed_tree` takes file dates from the folder listing and hashes on as many
  threads as the baseline step. A stat per file on two threads made Fallout's
  30,000 pictures wait 60 to 90 s.
- The Spike 2 decoders are also part of the audio encoder's cache keys. An
  edit there needs `tools/audio_key_carry.py`, or every project encodes its
  sounds again after the update.
- `multiboot_docker._PACKAGE_FILES` lists every module the rigs import, so a
  new import in one of those modules has to be added there.
