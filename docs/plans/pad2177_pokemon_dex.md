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

## Next (phase 2): more catchable species = more Insider properties

The 132 species with slot 0 (mostly evolved forms) can only be had by evolving. Found on LE 0.88:

- The record's +44 is read by the getter 0x586d00 (node+0x4c).
- Its 8 callers pass the slot to 0x7d23d0 or 0x7d22b0.
- Those return the player's u64 property value at that index. The value is either `player+0x1b8`
  (the Insider-logged player) or a per-player local array at 0x337ebc8 (16-byte stride).
- The index is bounds-checked against the global property count `*[0x3207e30]`.

**So a collection slot is a player-property index.** The 245 catchable species are the 245
`pok_pk_NNNN` properties (`pok_pk_0001`, `pok_pk_0004`, and so on: dex numbers, Ivysaur's 0002 absent),
out of 265 `pok_pk_` names.

Making another species catchable means:

- adding a property row (16-byte rows after "invalid", see PAD-2091) named `pok_pk_<dex>`;
- raising the count;
- giving the species that index as its slot.

Still to check: whether the per-player arrays are sized from the count at boot (then a longer table
is enough) or fixed. The table is relocated data, so it can't grow in place. The mode runtime would
point the table pointer at a longer copy. Offline Insider (padagent's properties.txt and
achievements export) then needs the new names too. That is PokeyCat's "collection storage through
Offline Insider" item, and it is the same job.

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
