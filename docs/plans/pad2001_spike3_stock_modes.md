# PAD-2001: Spike 3 stock mode tables

The Modes tab's "The game's own" modes (and their timers, titles and operator settings) now
work on Spike 3 cards. Before, `title_reader` stopped at a 64-bit game program, so a Spike 3
card listed none of the game's own modes and said "The app doesn't know the timers and awards
of ... yet". Now `stock_reader.generate` reads the program with the PAD-2000 64-bit analyser
(`stock_scan.program` -> `stock_scan64.Program64`), and a Write puts the staged numbers into
the card's encrypted games volume.

## What changed

- **Two new word kinds** (`stock_modes`):
  - `a64imm` (1 word): one `mov`. That is a `movz` (any 16-bit shift), a `movn`, or an `orr`
    of a bitmask immediate with `wzr`/`xzr`. The writer picks `movz`, then `movn`, then the
    bitmask form. A value none of them holds is refused with the nearest one that fits.
  - `a64movk` (2 words): `movz` hw0 + `movk` hw1 on the same register, any 32-bit value.
  - `skeleton` keeps sf and rd. `where_text` says "an instruction" / "two instructions".
- **ELF64 images.** `ElfImage` reads 64-bit program headers, and refuses a cut-short header or
  one with no loadable segment with a StockModeError.
- **The scanner on 64 bits.** `stock_scan.other_uses` and `_regs_at` hand an `a64` program to
  `stock_scan64` versions:
  - x0-x7 are arguments;
  - a call clobbers x0-x18 and x30;
  - a forward branch inside the function is followed;
  - a backward branch, `br` or tail call counts as a use.

  `settings_table`, `find_get_adjustment`, `const_return` and `kind_of` gained AArch64
  branches earlier in the ticket.
- **Known builds.** `KNOWN_STOCK` names the 10 library programs (AC/DC 0.87, Fallout LE
  0.81/0.82, Pokemon LE 0.82, Pokemon Pro 0.87, Star Wars 2025 LE 0.96 / Pro 0.84, Star Wars
  ELG 1.10, Transformers LE 0.96, Walking Dead LE 0.92). `READER_REV` is not bumped, because
  only the 64-bit path changed and the 32-bit tables are the same.
- **Write.** `spike3_write.write_card` calls `_stock_words` after the card is complete:
  - It only runs when the project manages the game's own modes (`engine._stock_mode_managed`).
  - `spike3_settings.stock_words` plans `plan_overlay` on every program `programs(reader)`
    gives, that is the title's own `game` and a modes card's `pad/padmode/game.pad` copy.
  - The new `_patch_in_place` patches it in the games volume. It writes the changed runs,
    refreshes `.sidx` and records `send_ranges`. `bake` now runs on the same helper.
  - A failure stops the Write with "The game's own modes: ..., so this card is not complete."
  - `plan_overlay` leaves operator settings to `bake` on a 64-bit program, because Spike 3
    settings are not program words.

## Results on the library (D:/Pinball/images/Stern/spike3)

| Title | Modes | Word rows | Settings | Tab rows |
|---|---|---|---|---|
| AC/DC Remastered 0.87 | 32 | 0 | 10 | 17 |
| Fallout LE 0.82 | 32 | 30 (1 timer) | 21 | 103 |
| Pokemon LE 0.82 | 27 | 27 | 40 | 40 |
| Pokemon Pro 0.87 | 28 | 28 | 42 | 42 |
| Star Wars 2025 LE 0.96 | 61 | 55 | 164 | 243 |
| Star Wars 2025 Pro 0.84 | 46 | 39 | 9 | 12 |
| Star Wars ELG 1.10 | 9 | 0 | 4 | 6 |
| Transformers LE 0.96 | 36 | 36 (2 timers) | 52 | 117 |
| Walking Dead LE 0.92 | 28 | 0 | 20 | 34 |

Every word row is the program's own word (`site_state` "stock"), and `identify` matches each
build by sha1 (`test_a_spike3_titles_own_modes_read_and_every_word_is_its_programs`).

## Decisions

- **Spike 3 award points are not in the game program.** Awards are `BDLMode...Award` objects
  driven by Godot data, there are no score settings, and the round-number runs in the data are
  Godot timing constants. So `award_add` stays `?`, and the tables hold mode titles, timers
  and operator settings. The 32-bit-only award finders in `stock_scan_cpp` are left alone.
- **What starts a mode is read (PAD-2826).** `spike3_starts.py` finds the mode START virtual
  (v[50] on Pokemon, v[30] on Star Wars, v[11] on Fallout and Transformers), follows each call
  of it back to the mode objects it can be made on, and names the rule, mode or switch the call
  is in. A mode whose start can't be told apart (code that starts "the next stage" of several
  modes) gets no start line, and its page says the app did not find it. The same pass adds the
  operator settings a mode reads through a virtual (its ball save) or a helper only it uses.
  Modes named now: Pokemon LE and Pro 25 of 28, Star Wars LE and Pro 57 of 61, Transformers
  27 of 39, Fallout 11 of 31.
- **The Spike 2 C++ games get the same lines (PAD-2826).** `spike2_starts.py` reads 32-bit ARM with the
  same rules. Played on the emulator, King Kong LE 1.03 and Jurassic Park LE 1.16 started five named modes,
  each from the call site the table gives. A mode whose number the game keeps in memory (King Kong's Pit
  multiballs, Star Wars' planet missions) stays "did not find": the program alone does not say which it is.
- **The loop-head tracker fix also feeds PAD-2000.** `written_in` now follows registers across
  a loop head. That only added clip owners, and each one matches its clip's name:
  - Fallout's `VaultMB_*` -> Vault Multiball (11 -> 13 own copies in the PAD-2000 test);
  - Pokemon's `PK_Charmander*` -> Story Charmander 1 and `PK_PikachuVsRaichu_Award5` ->
    Pikachu 1.

  AC/DC and Walking Dead are unchanged.
- **The Modes tab crashed on the new kinds.** `where_text` had no words for them, so
  `refresh_stock_modes` raised and every Spike 3 mode said "nothing of it to change here".
  Fixed, and tested for each kind and every library row.

## Rig proof (Ubuntu distro, Spike 3 emulator, muted, hidden)

Pokemon LE 0.82: all 27 mode-title rows were staged (each mode gets the next one's title).
`plan_overlay` put 27 of 27 new words in the game program, and the card ran with that program
(`s3proof_p.sh`, `PROOF=fullgame`, gdb on the patched qemu's stub).

- With the patched program the game booted and played a full 3-ball game to game over
  (480 s run).
- At attach, gdb read each title function from the game's live memory and called it. Patched:
  **27 of 27 return the staged title** (e.g. Team Rocket Multiball 1, word `5281a220`, 3345;
  stock 3412). Stock card: **27 of 27 return the stock title**.
- No title function was called during plain play: Pokemon asks for a mode's title only when the
  mode starts, and no mode started in the run.

**The Write hook on a real card** (a sparse copy of Fallout LE 0.82, as PAD-1998 proved
`bake`): Vault Multiball's title 3491 -> 3437 and Radaway Hurry Up's timer 30 -> 45 were
staged, then `spike3_write._stock_words` was run. Reading the written card's games volume
back:
- both rows are "ours" (`528005a0` = 45, `5281ada0` = 3437);
- every other word row is still stock;
- `send_ranges` has the 2 changed words;
- Compare's probe finds 0 stale `.sidx` records of 2918.

Scratch: `C:/tmp/PAD-2001/write_proof.py`, `C:/tmp/PAD-2001/rig` (`run.sh`, `titles.py`, `hits_titles.log`, `hits_stock.log`).

## Tests

- `tests/test_pad2001_spike3_stock_modes.py`:
  - the mov decoder and encoder (checked against capstone), refusal with the nearest value,
    the `movz`/`movk` pair;
  - ELF64 address lookup, "ours"/"differs" site states, the Modes tab's words per kind;
  - `plan_overlay` on 64 bits, `stock_words` (title program + `game.pad`), the write hook's
    gating, and `bake` on the shared patch;
  - the library sweep.
- `tests/test_pad1272_spike3_modes.py`: a 64-bit program reads the game's rules too.
- `tests/test_pad2000_spike3_clip_modes.py`: Fallout's own copies 11 -> 13.
- Shots: `scripts/shot_pad2001.py` (Modes tab, Fallout LE 0.82, Radaway Hurry Up timer
  30 -> 45, on a fresh title cache).
