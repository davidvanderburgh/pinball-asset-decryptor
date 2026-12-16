# PAD-2153: counts-as shots and rules rewritten in C on Spike 3

Spike 2 has had two ways to change how the game's own modes score shots:

- **Counts as / instead of** (item 160, `stock_remap.py` writes `stock.cfg`). A shot of the operator's choosing
  counts as one of a rule's own shots while that rule runs, or takes its place.
- **Rules rewritten in C** (item 161, `stock_rewrite.py`, `pad_stock.h`). A code mode registers
  `PM_STOCK_HANDLER(rule, fn)`. Its handler gets every shot the rule gets, and may hand the shot back to the game's own
  code through `pm_stock_call_original`.

This ticket brings both to Spike 3 (AArch64, `mode64.so`).

## What differs on Spike 3

- **Rule objects are static.** The C++ cmode framework keeps every mode object in .data. So each port `rule` line
  names its object (`rule <id> <vtable> @<object> <name>`), and the runtime wraps the shot slot on that object's
  vtable. No manager lookup is needed. Spike 3 is PIE, so the runtime adds the game base to each address.
- **The slots move.** Fallout uses shot v[47], active v[18], lit v[29], and the per-player lit field at +0x30.
  Transformers uses 42 / 17 / 28 and +0x20. The ports carry these as `value stock_slot_*` / `stock_field` rows.
  `stock_shot_arg 1` / `stock_factor_arg 2` say which a64 argument registers hold the shot and the factor.
- **The game's shot bits are their own numbering.** A rule tests the game's cshot bits, not the port's
  switch-shot masks. A Spike 3 port therefore lists them on `gshot <mask> [@<first light id>] <name>` lines. Each is
  named by the insert of the shot's first lamp; a second shot of the same insert is "<name> 2". Bits with no insert
  are listed last as "Shot 0x…".
- **stock.cfg on a gshot port is written as masks.** The names go on the comment line above each row, so the
  runtime never has to guess between the two numberings. The runtime also reads names (the gshot ones on such a
  port), and the lit-insert stand-in finds the inserts of a shot through its `@light`.

`pinball_decryptor/plugins/stern/stock_rules64.py` reads all of this from the game program (the cmode scan in
`stock_scan_cpp`, the lamp table in the port) and writes the block into the port. Run it as
`python -m pinball_decryptor.plugins.stern.stock_rules64 <port> <game program>`. `tools/spike3_emu/s3port.py` now
adds the block to every Spike 3 port it drafts.

## Titles

| Title | Result |
| --- | --- |
| Fallout LE 0.82 | 32 rules, 51 game shots. Both features rig-proven (below). |
| Transformers LE 0.96 | 36 rules (ids 1-34, 1000, 1001), 40 game shots. Both features rig-proven (below). |
| Pokemon LE 0.82/0.87/0.88, Pokemon Pro 0.87/0.88, Star Wars 2025 LE 0.96 / Pro 0.84 | Not applicable. These use the "crule" framework, where the manager hands each rule its lit mask, not a shot. There is no per-shot call to wrap, so there is nothing for a counts-as row or a C handler to take. `stock_rules64.read` says so. |
| AC/DC 0.87, Star Wars ELG 1.10, Walking Dead 0.92 | Not applicable. Plain-C programs with no C++ rule objects. |
| Fallout LE 0.81 | No Spike 3 port exists for this build, so no mode feature runs on it. |

## Rig proofs (Spike 3 rig, hidden, muted)

- **Rules in C, Fallout LE 0.82.** A probe code mode registered handlers for all 32 rules. Each handler logs what
  reaches it, calls `pm_stock_call_original`, and returns DONE. All 32 rules were wrapped. Rule 31 (Radio Anything
  Goes, active at game start) got game-bit shots with factor 1. Its lit field cleared the hit bit through the
  game's own code, e.g. `shot 0x4000000001 … field 0x61c0094080 -> 0x21c0094080 active 1`.
- **Counts as, Fallout LE 0.82, shipped `mode64.so`.** The stock.cfg was written by `stock_remap.write_file`:
  "Pip-boy Right Ramp 2" counts as "Radroach Target 2" for rules 26–31. Log:
  `counts_as 31 Radio Anything Goes: 0x10000000 (Pip-boy Right Ramp 2) -> 0x10000 (Radroach Target 2)`, then
  `1 insert(s) of 0x10000000 lit ffff00`, then `rule 31 shot 0x10000001 counts as 0x10001`, and the inserts were
  handed back once the target bit cleared.
- **Rules in C, Transformers LE 0.96.** The same probe (handlers for ids 0-35) wrapped all 34 of rules 1-34 through
  slot v[42] (active v[17], field +0x20). Rules 21 (Mission Golden Lagoon) and 25 (Dinobot Objectives) got game-bit
  shots with factor 1, and the game played on. Rule 21's lit field moved on Left Ramp through the game's own code:
  `shot 0x4000001 … field 0xec001e00 -> 0xf8001e00`. The probe's handler for "rule 35" was refused as unnamed, as it
  should be.
- **Counts as, Transformers LE 0.96, shipped `mode64.so`.** stock.cfg by `stock_remap.write_file`: "Dead End" counts
  as "Left Ramp" for rule 21. Log: `1 insert(s) of 0x8000 lit ffff00`, then
  `rule 21 shot 0x8001 counts as 0x4000001 (p1, field 0xec001e00, #1)`, and the inserts were handed back as the
  target bit cleared on that hit. The mission a game opens with depends on the start presses, so a run where
  Golden Lagoon is not live shows the row loaded and nothing to swap.
- A rule that has a C handler gets its shots there first; a counts-as row for the same rule then never sees them.
  That is the Spike 2 order too: the C handler decides.
- Both counts-as proofs were run again after main was merged in and `mode.so` / `mode64.so` rebuilt.
- The same runs found an old bug: `stock_shot()` refused a numeric mask written before `->`, because `number()`
  steps past the following space. This is fixed for both platforms.

## Not changed

The Modes tab's "Rewrite this mode's shots in C…" button stays disabled on Spike 3 for the same reason as on
Spike 2: no rule ships a template yet (PAD-691). A rewrite is a code mode written against `pad_stock.h`, as the
probe above is.
