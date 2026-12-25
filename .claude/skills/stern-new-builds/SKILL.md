---
name: stern-new-builds
description: Bring Stern's newest SD-card builds into the card library (compacted, replaced builds archived) and add PAD support for each new build - ports, modes, editions, music, spoken scores, tests, docs. Use when Stern ships game updates or a ticket asks for "the latest Stern images".
---

# Stern new builds

Stern's SD-card page (https://sternpinball.com/support/sd-cards/) lists
only the current build of each game, and older builds vanish from Stern's
servers. The library at `D:\Pinball\images\Stern` keeps every build:

- the newest build of each game sits in its platform folder (`spike1`, `spike2`, `spike3`);
- replaced builds go to that folder's `older versions`, with a line in its `moved.log`;
- everything is stored compacted. Spike 2 and Spike 3 cards are sparse
  (`pinball_decryptor/core/sparse_card.py`), and on Windows every card is
  NTFS-compressed as well.

The app's card lists read only the platform folder, never `older versions`.
Tests and rig scripts that name an older build still find it:
`tests/stern_cards.py` (`card(path)`) and `tools/spike3_emu/s3run.sh` fall
back to `older versions`.

## 1. See what is new

```
python scripts/stern_library.py check
```

Each line is UPDATE (a newer build of a game the library holds), NEW_GAME
(a title the library has never held) or OTHER_MODEL (a model of a held
title that the library does not keep, such as a Pro when only the LE is
held). Add `--all` to see the HAVE lines too. Also run the code-watch skill
(`pinball-code-watch`, `--only stern`) when you want the curated view.

## 2. Download, unpack, archive

Downloads are untrusted data. They go to their own folder, outside the repo:

```
python -I scripts/stern_library.py fetch --into D:\Pinball\incoming\PAD-<n>        # UPDATE + NEW_GAME
python -I scripts/stern_library.py ingest D:\Pinball\incoming\PAD-<n>\*.zip         # unpack compact, then archive
python scripts/stern_library.py archive --dry-run                                   # what would move
python scripts/stern_library.py compact                                             # anything not compacted yet
```

- `fetch` resumes a broken download. A 64 GB Spike 3 card is a 3 to 14 GB
  zip; give it time and run it in the background.
- `ingest` unpacks each zip straight into a sparse card (never full size on
  disk), NTFS-compresses it, deletes the zip (unless `--keep`), then moves
  every replaced Release build into `older versions`.
- Only `.Release.` builds are compared and moved. Custom cards (upscales,
  Heisei editions, variants) stay where they are.
- Check free space on D: before you start. Allow about 7 GB per Spike 3 card
  and 4 GB per Spike 2 card once compacted.

## 3. Add support for each new build

Model each build on the last ticket that did the same for that platform:
PAD-2016 (Pokemon 0.88, Spike 3: commits 5c72dbdb2 and 170580945) and
PAD-2185 (Godzilla 1.17, Spike 2: commits b70b835a9, 949e8a5e2 and
cf587f536). `git show --stat <commit>` lists every file a build touches.

### First, both platforms: ship what the app works out

`python scripts/make_shipped_reads.py D:\Pinball\images\Stern\spike2 D:\Pinball\images\Stern\spike3`
reads each new card once and writes `plugins/stern/data/shipped_reads.json.xz`, so the build
opens ready on the user's computer (PAD-2331, `docs/plans/pad2331_shipped_reads.md`). Do it
before the proven port exists: a Spike 2 build then ships with its derived port, about a minute's
work each user would otherwise wait for. Run it again after adding or changing any port, recipe,
`portgen.REVISION` or `READER_REV` (`tests/test_pad2331_shipped_reads.py` fails until you do),
then once with `--check`.

### Spike 3 (no in-app derive: an unknown build has no modes until its port ships)

1. **Port.** Draft it from the build it replaces:
   `python tools/spike3_emu/s3port.py <old ELF> <old port> <new ELF> -o draft.port --game G --version V`,
   then review it into `tools/spike2_emu/modes/sdk/ports/spike3/<game>-<ver>.port`.
   The ELF is `/games/game` from the card's store tree (`s3store.py build <card>`, then `s3store.py path <card>`).
2. **Title env.** Bump `CARD` and `PORTNAME` in `tools/spike3_emu/proofs/titles/<game>.env`,
   and note the old build in its header comment. Check `proofs/modes/<game>/*.cfg`.
3. **Switch census.** `TITLE=<game> DRAFT=<draft> SLOT=N OUT=<dir> bash tools/spike3_emu/proofs/s3census.sh`
   gives `<game>-<ver>.switch_ids` beside the port.
4. **Rig proofs** for every table the old build is in (`s3proof.sh`
   PROOF=ballsave|mb|coil|stackmb|game ...). Follow "The proof pass on a
   Spike 3 port" in `docs/plans/spike3_modes.md`. Take a rig with
   `riglock take --any PAD-<n>`. Keep runs muted, and set PAD_LABEL,
   PAD_SLOT and PAD_HIDDEN=1. Take Spike 3 slots with
   `bash tools/spike3_emu/s3slot.sh free`, one Spike 3 rig at a time.
   - The store evicts idle trees within minutes. In the same script,
     right before each rig run, do `python3 s3store.py path <card> ||
     python3 s3store.py build <card>`.
   - Games whose start menu opens on held flippers (Walking Dead) need
     `MENU_OPEN=flippers MENU_STAGGER=1` for the challenge proof, or the
     game starts a normal game instead.
   - Title clips: `tools/spike3_emu/proofs/clipproof.sh` proves the
     TITLE_SCENES bank plays.
   - Run long rig jobs with a long background timeout; a 10 minute cap
     kills them half way.
5. **Tables.** Add `"<game>-<ver>/spike3"` to each proven table in
   `pinball_decryptor/plugins/stern/mode_project.py` the old build is in
   (MULTIBALL_PROVEN, BALL_SAVE_PROVEN, STACK_*, PLACE/DONE/WITH_PROVEN,
   WIZARDS, CHALLENGE*, HELD_COILS, TOYS, SPARE_IO, LAMPS, VIDEO_PROVEN_SPIKE3,
   SWITCH_SHOTS/EDGE, BUTTON_SHOTS, TITLE_SCENES), but only once proven.
6. **Stock reader.** `make_shipped_reads.py` (above) covers it; `stock_reader.KNOWN_STOCK` is
   only for older builds the shipped answers don't hold.
7. **Editions, music, spoken scores.** Add the build to `editions.py`
   (SPIKE3_PROVEN / SPIKE3_FULL), `spike3_music.py` (PROVEN / NO_ROW) and
   `accessibility.py` (score carriers `<game>_<ver>_spike3`, measured with
   `s3soundcensus.sh` and `s3carriers.py`). Add it to `mode_sounds.TITLES_A64`.
   A new build can gain the spare setting an old one lacked (WD 0.95 can
   take EDITION and MUSIC MODE, 0.92 could not). Walk both on the rig with
   `tools/spike3_emu/proofs/edmusproof.sh` before adding it to PROVEN.
8. **Tests.** Copy the build's pair from `test_pad2016_pokemon_088_*`, then
   update the Spike 3 tests that list every build
   (`grep -rln "0_88_spike3\|0.88" tests`).

### Spike 2 (the app derives a missing port, but ship one)

1. Port and recipe: `ports/<game>-<ver>.port` and `ports/recipes/<game>-<ver>.recipe.gz`,
   made with the `newbuild/` rig jobs (`checkjob.sh`, `stamp.py`).
2. `make_shipped_reads.py` (above) again, as the new port replaces the derived one, then
   `python scripts/make_stock_prints.py D:\Pinball\images\Stern\spike2`.
3. Godzilla only: `python scripts/make_clip_zooms.py <LE card.raw> <Pro card.raw>` with the new
   cards, for the Video tab's zoom list (PAD-2440, about 5 minutes a build).
   Then add the build to `BUILDS` in `tests/test_pad2440_clip_zooms.py`.
4. Proven tables in `mode_project.py`, `menu_settings.PROVEN`,
   `sound_modes.PROVEN / TURN_PROVEN`, `mode_sounds.TITLES`.
5. Tests: `test_stern_game_rules`, `test_stern_mode_runtime`, `test_stern_stock_modes`.
6. Mind the November 2026 framework changes (coil record 0x70, renumbered
   adjustments, video layout). See `docs/plans/pad1555_stern_nov_2026_builds.md`.

## 4. Docs and checks

```
python scripts/support_docs.py --write
python scripts/parity.py --write
python -m pytest -q tests/test_stern_library.py <the build's tests>
```

Write down the state of each build (ingested, port, proofs, tables) in the
ticket's plan under `docs/plans/`. Each build is usually a run of its own.
