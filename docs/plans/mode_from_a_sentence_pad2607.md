# A mode from a sentence (PAD-2607)

New mode > Blocks has a box: type what the mode should do, get a Blocks mode.

- **The model proposes, the code decides.** Qwen3-4B-Instruct-2507 (int8, CTranslate2, processor only, about 4 GB,
  `core/payloads.py`) writes a few plain lines (`NAME`, `TIME`, `START`, `ON <when>: <do>`, `CANNOT`).
  `core/mode_writer.py` runs it and reads them into a plan.
- **The sentence is read a second time, without the model.** `core/mode_words.py` finds the numbers, shots and asks in
  the sentence itself and holds the plan to them. A number nobody used, a shot the game does not have or a word it
  does not know is a reason to refuse. Slips with one right answer are put right. A complaint of the "could not work
  out" sort gets one more try by the model.
- **Nothing half made.** If any part cannot be done the page says which, and no mode is made.
- **A maker's own part is the builder.** `plugins/stern/mode_from_words.py` turns the plan into a Blocks program. For
  another maker: write that builder, say what the game can do (`can`), and add the maker to `mode_writer.offered`.
- **Proof.** `tests/test_pad2607_mode_writer.py` needs no model. `scripts/proof_pad2607.py` and `.sh` play modes made
  from sentences in the emulator and compare the machine's points with the simulator's.
