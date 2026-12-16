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

## Phase 2 (done): more catchable species = more Insider properties

The 132 species with slot 0 (mostly evolved forms) can only be had by evolving. Found on LE 0.88:

- The record's +44 is read by the getter 0x586d00 (node+0x4c).
- Its 8 callers pass the slot to 0x7d23d0 or 0x7d22b0.
- Those return the player's u64 property value at that index. The value is either `player+0x1b8`
  (the Insider-logged player) or a per-player local array at 0x337ebc8 (16-byte stride).
- The index is bounds-checked against the global property count `*[0x3207e30]`.

**So a collection slot is a player-property index.** The 245 catchable species are the 245
`pok_pk_NNNN` properties (`pok_pk_0001`, `pok_pk_0004`, and so on: dex numbers, Ivysaur's 0002 absent),
out of 265 `pok_pk_` names.

What was found:

- The table is 266 rows of 24 bytes, `{i64 -1, char *name, u64 flags}`, "invalid" first, at 0x3217568
  (LE). The code reaches it only through GOT word 0x3208240 (35 sites), and its count (a .rodata 266)
  only through GOT word 0x3207e30 (41 sites). Pro 0.88: 0x320a250 and 0x3209e38.
- Nothing is fixed at 266. The static constructor 0x4a9200 mallocs each per-player store as count x 8,
  and every loop and getter reads the count through its GOT word.
- The species map (std::map at 0x33375e8 LE, 0x33377a8 Pro) is built by a static initialiser, so it
  is complete by the game's first tick.

What the card does (`pokemon_dex.Dex.dex_cfg`, `dex.cfg` next to the 64-bit runtime):

- `props <table GOT> <count GOT> <count>`, one `prop pok_pk_<dex> <flags>` per species a pool names
  that has no slot, `map <map> <species>`, `slot <dex> <index>`.
- The runtime (`dex_arm`, in its constructor, before the game's own) checks the count and the
  "invalid" row, copies the table with the new rows after it, and points both GOT words at the copy
  and the new count.
- On the first tick (`dex_slots`) it checks the map's size and walks it, giving each species its index.
- Offline Insider reads the card's dex.cfg and adds the same names to properties.txt and the
  achievements, so padagent keeps them.

Rig proof (slot 177, LE 0.88, Forest with Ivysaur at weight 900, `tools/spike3_emu/proofs/pad2177`):
mode.log "1 player property added after the game's 266 (pok_pk_0002 .. )" and "1 of 1 species made
catchable"; the game's own reset (0x7d1640) stores into index 266 at boot; Ivysaur is picked and shown
on the Discover screen and offered for CATCH.
With `PROPS=1` the kit also breaks at the 11 getter calls behind the slot getter 0x586d00 and logs any
read past 266: the game's own collection code (0x5885a4) reads property 266 every time Ivysaur comes
up, with no bounds failure. A full catch was not landed on the emulator (CATCH stays at C-A-T-C with
the captive ball alone), so the store of a caught value into 266 is not seen yet; the reset store and
those reads are the same index path a catch uses.

## Next (phase 3): species beyond 377

The records are built by code, not data, so new species need code. The 64-bit mode runtime that a
modes card loads would:

- add rows after the map constructor returns (std::map insert, or call the constructor again with a
  longer array);
- give each row a name string and an asset id that the owner's Godot assets provide (PokeyCat's
  project already has all 1,025).

What the record fields drive (LE 0.88):

- Each field has its own getter, six in a row: 0x5869c0 (+24 value), 0x586a90 (+32 type1),
  0x586b60 (+36 type2), 0x586c30 (+40 asset id), 0x586d00 (+44 slot), 0x586dd0 (+48 flag). Each walks
  the map by dex and returns node+0x38 .. node+0x50.
- The asset id has one reader, 0x5c75c0 at 0x5c81b4. It hands the 16-bit id to 0x7b7c20 and then twice
  to 0x7b81b0, the sound calls, so the asset id is most likely the species' cry sound, not a picture.
- The program embeds Godot. The species screens are Godot scenes in the game's asset pack, not in the
  program: `res://scenes/pokedex_cine/pokedex_cine.tscn`, `pokemon_battle.tscn` and
  `pokedex_char_select.tscn`. So a new species needs both halves: a map record from the runtime (name,
  types, value, evolves_from, slot, cry), and its art plus whatever lookup those scenes use (by dex
  number or by name) in the pack. Next step: open the pack with GDRE and read how those scenes
  find a species' picture.

The species CSV PAD already exports (`dex,name,evolves_from,type1,type2,value,collection_slot`) would
become the import format, plus an asset column. Pools can then name new species. `check()` must then
take the expanded roster.
