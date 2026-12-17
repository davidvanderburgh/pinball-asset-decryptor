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

## Phase 3 (done): species beyond the program's 377

How the game finds a species (LE 0.88, read from the pack with GDRE):

- `scripts/pokemon_data.gd` reads `res://data/pokemon_data.txt`, a CSV
  (`number,name,energy_type_1,energy_type_2,biome,relative_scale,size,hit_points,evolves_from,...,in_game,collectable,batch`).
- Pictures are found by listing `res://scenes/shared_items/gfx/char_3_up/left/` (and `right/`,
  `pokedex_tiles/`) for files named `NNN_*.png`, by the dex prefix.
- The stock CSV and pictures already hold 6 species the program has no record for: Articuno, Zapdos,
  Moltres, Lugia, Ho-Oh, Rayquaza (in_game FALSE).

What PAD does:

- `pokemon_dex.godot_species` turns CSV rows that have a picture into records: value = hit_points,
  evolves_from by name, types by the alphabetical type index the program uses (checked on all 377).
- `card_dex` reads them from the card's pack, or from the Godot project PAD-2090 extracted, when the
  project has one. So an owner's own species (row + picture added in that project) can be used too.
- A species is added to the game only when a pool meets it (weight > 0) or it evolves from one that is
  met. It is staged with the pools (`"new"`) and written as `species` lines in dex.cfg, each with its
  own player property after the made-catchable ones.
- The 64-bit runtime inserts each one in the species std::map (`_Rb_tree_insert_and_rebalance`,
  dlsym'd from the program) after the constructor ran.
- The cry id is 0 for added species: the sound reader skips id 0, so they are silent. Their art and
  name come from the pack as for stock species.

Rig proof (Ubuntu slot 177, LE 0.88, Articuno weight 2000 in Forest): mode.log says "1 of 1 new species
added (Articuno), the map holds 378"; gdb logs Discover picks of 144; the game reads property 266
(Articuno's) after the pick; the DISCOVER screen shows Articuno (artifacts/PAD-2177/rig_articuno_discover.png).

Owner's own species, end to end (run 6): `proofs/pad2177/owner_species.py` makes a Godot project with a new row,
Shinx (403, in neither the program nor the stock data), and three new pictures, and runs the app's Write planner
(`spike3_godot.plan_write`) to rebuild main.pck ("4 project file(s) (3 new)"). `mkdex.py owner` reads that project the
app's way (`project_godot`) and stages Shinx in the Forest. On the rig with the rebuilt pack and the program: the runtime
says "1 of 1 new species added (Shinx), the map holds 378"; Discover picks 403; the game reads property 266 (Shinx's)
at 0x5885a4; DISCOVER shows the owner's picture on the Electric card (artifacts/PAD-2177/rig_owner_shinx_discover.png).
Every species the program has (Turtwig and the later ones included) already has a picture in stock 0.88.
A completed CATCH was never landed on the emulator (after Discover the driver's shots start other modes); the slot
the catch stores into is the one the game is proven to read.

## Round 2 (done): pools past the game's 242 rows

Reopened: loading a file only re-split the 242 rows. Now the pools can grow to
8192 rows (MAX_ROWS).

- The 4 pools share one rodata block, which 18 instruction sites lay out (9
  `add` offsets, 6 counts and 3 sizes, in the pick, the getter and the list
  builder). An adrp+add pair sets the block's base, and the same base also
  anchors later tables. `_pool_anchors` keeps only the 9 pairs whose register
  next indexes a pool (an `add` below 8*242 or a load). The pick's pairs at
  +0x800 are left alone.
- When the pools don't fit, the program stays stock. dex.cfg carries
  `pools`, `rows`, 9 `anchor` and 18 `pin` lines, all computed from the
  card's stock program. mode64.so (`dex_pools_arm`) checks every word first
  and moves nothing if one differs. It then maps a block within adrp reach
  of the game, fills it and rewrites the anchors and pins.
- In the big layout, an array whose offset passes 4095 bytes starts on the
  next 4 KB and uses `add ... lsl #12`.
- If the card can't carry the mode runtime, the game keeps its own pools and
  the log says so.
- The Encounters page adds a Pokemon to a place by number or name, and takes
  one out (`enc_add`, `enc_remove`).
- Proof: Unicorn `scripts/proof_pad2177_pools.py` on 1269 rows gave odds
  exactly equal to the weights in all 4 places, on LE and Pro. On the rig (LE
  0.88, slot 177), mode.log reported "1269 encounter rows ... 9 bases, 18
  sizes repointed". 11 Discover picks matched `check.py` with POOLS= and 0
  mismatches, including Parasect from Mountain row 1024+.

## Round 3 (done): "was caught" with no name

Report: the catch screen and the side panel read "WAS CAUGHT!" with no name, for
a species the program doesn't have. Discover, the end-of-ball Pokedex text and
the encounter name all worked.

- The catch text is the program's own. At 0x58b908, `bl 0x5868f0` looks the
  caught dex up in the species map at 0x33375e8 (a lower_bound on node+0x20,
  returning node+0x30, the name). A dex that isn't there gives "" (0x263ad10),
  and that is the %s of text 3408 "%s WAS CAUGHT!". Eight call sites use this
  lookup, all in catch code. Discover and the Pokedex text come from the Godot
  data, so they name any species.
- Only the 64-bit mode runtime (dex.cfg `species` lines) adds a species to that
  map. A card that can't carry the runtime (multi-boot without the preview, a
  host refusal, no room to grow the partition) gets no dex.cfg. Before this
  round, its pools still sent the game to added species, which the game could
  neither name nor keep.
- Fix: `pokemon_dex.patch(..., carried=False)` now leaves out the rows that only
  the runtime serves, whether they are added species or species made catchable.
  A place left with no weight keeps the game's own rows. The write log names
  what was left out. `spike3_write` passes `carried` from whether the mode
  write kept a dex.cfg.
- Proof: on the rig (LE 0.88, slot 177), with the runtime the program's lookup
  (picklog.py NAMES=1 mirrors 0x5868f0) gave dex 144 -> 'Articuno' with the map
  holding 378. Without the runtime it gave dex 144 -> '' with the map holding
  377, which is the reported blank. Tests in test_pad2177_pokemon_pools.py
  cover what a card without the runtime keeps.
