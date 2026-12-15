# PAD-2177: Pokemon (Spike 3) species and encounters

PokeyCat asked, for Pokemon LE 0.88, for:

- native species registration beyond the stock roster;
- editable Discover encounter pools and weights;
- more species for Capture, evolution and team selection;
- more collection storage through Offline Insider;
- CSV/TSV import of species and encounters;
- a fit with the mode SDK and asset replacement.

## Done (phase 1): encounter pools

Code: `plugins/stern/pokemon_dex.py`, the Play options > Encounters page (`webui/tabs/playopts.py`,
`static/js/tabs/playopts.js`), and the card write (`spike3_write._stock_words`).

**Roster.** The game builds its species map in the one function that references "Bulbasaur" (LE 0x48be00).
That function fills a stack array of 56-byte records, then calls the std::map constructor (LE 0x587f00) with
n = 377. `_roster` runs that function under unicorn and stops at the constructor, so PAD reads the roster
the same way on every build.

Record layout:

| Offset | Field |
|---|---|
| +0 | dex (key) |
| +8 | dex |
| +16 | name pointer |
| +24 | value (40/60/80 by stage) |
| +28 | evolves_from |
| +32 | type1 |
| +36 | type2 |
| +40 | asset id (0x2bf and up) |
| +44 | collection slot (0 = can't be caught directly; 245 species have one) |
| +48 | flag |

**Pools.** There are four read-only arrays of {u32 dex, u32 weight} in one block (LE 0x2652d80, Pro 0x2656fc0):

| Biome | Name | Rows | Offset |
|---|---|---|---|
| 2 | Forest | 75 | +0 |
| 0 | Lake ("Coast" in the program) | 53 | +0x260 |
| 1 | Desert | 56 | +0x410 |
| 3 | Mountain | 56 | +0x5d0 |

Each array starts on a 16-byte boundary, so the block has room for 242 rows. The code that reads the
block (pick 0x592240, pool getter 0x592cf0, species-list builder 0x594ae0 on LE) has 18 sites that
hold the offsets, counts and byte sizes. `_pool_sites` finds all 18 with capstone and refuses a build
where they don't come to exactly 3 per offset, 2 per count and 1 per size.

Desert and Mountain share one count immediate. When their lengths differ, the shorter one is padded
with weight-0 copies of its first row. Weight 0 is never picked, but the padded species shows twice in
that biome's species list.

**Write.** The patch is same size: rows, offsets, counts and sizes are rewritten in place, in the
title's program and in a modes card's game.pad copy. It is staged as `pokemon_pools` in
`.staged_changes.json`.

**Proof.** `scripts/proof_pad2177_pools.py PROGRAM [pools.csv]` runs the game's own pick under unicorn
for every rand value. The edited pools give exactly the edited odds on LE and Pro 0.88, weight 0 is
never picked, and the "just met" exclusion still works. The stock round trip is byte-identical. Tests:
`tests/test_pad2177_pokemon_pools.py`. The real-program tests need `PAD_S3_PROGRAMS` pointing at a
folder holding `pokemon_le-0.88.game` and `pokemon_pro-0.88.game`.

## Next (phase 2): more catchable species

The 132 species with slot 0 (mostly evolved forms) can only be had by evolving. To make one catchable,
it needs a collection slot. Still to find:

- what reads +44 (ldr with #0x2c off a species record);
- how big the caught-set storage is (245 slots), and where it is saved (NVRAM or the game's save file);
- which Insider properties carry it (`pok_pk_*`; see PAD-2091's properties.txt).

If storage is a fixed 245-entry array, a new slot needs that array grown. That is the mode runtime's
job (phase 3), not a same-size patch.

## Next (phase 3): species beyond 377

The records are built by code, not data, so new species need code. The 64-bit mode runtime that a
modes card loads would:

- add rows after the map constructor returns (std::map insert, or call the constructor again with a
  longer array);
- give each row a name string and an asset id that the owner's Godot assets provide (PokeyCat's
  project already has all 1,025).

The species CSV PAD already exports (`dex,name,evolves_from,type1,type2,value,collection_slot`) would
become the import format, plus an asset column. Pools can then name new species. `check()` must then
take the expanded roster.

## Next (phase 4): Offline Insider collection storage

This follows phase 2. If more slots need more Insider properties, padagent's properties.txt and the
achievements export need the new `pok_pk_` names.
