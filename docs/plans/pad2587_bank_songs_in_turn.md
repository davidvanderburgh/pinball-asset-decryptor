# PAD-2587: files in turn, and at random, for music-bank songs

Play in turn / At random took only the sounds of `image.bin` (`idxNNNN`). A title that keeps its music in banks of its
own (`image-scNN.bin`, extracted as `music_catNN_NNNN`) refused it on every one of those songs: 137 on Fallout LE.

| platform | where the files go | runtime lines |
|---|---|---|
| Spike 3 | records appended to the song's own bank, keyed as a music mode's (PAD-1358: `free_key`, `BANK_KEEP`) | `turn <k> <song key> <file key>`, `random <song key>` |
| Spike 2 | a sound bank of the app's, one fragment per game sound id that plays the song (PAD-1378's road) | `tsid <k> <turn key> <game sid> <our sid>`, `random <turn key>` |

- The song itself is file 1. The mode runtime needed no change on either platform.
- The slot number is `sound_modes.bank_slot_key` (below zero), on the card's record too, so an extract gives the files
  back to the song. Spike 3 cards written before wrote the bare record number for a music mode's file on a bank song;
  `_read_slot` takes the bank off the file's name for those. A Spike 3 extract did not read a card's record back at
  all; it does now, as a Spike 2 one.
- On Spike 2 the turn key is `bank_turn_key(slot)`. Two songs a sound id plays both cannot both turn it: the longer has it.
- Dungeons & Dragons (Spike 2) has no room for another bank, so its bank songs stay refused, as for music modes.
- A sound id can play a song in parts. A file takes the place of the one part; the next part follows it as it does on
  the stock card (Fallout LE's request 95 plays record 0 of bank 1, then goes on).

## Proof (2026-12-27, hidden and muted)

`tools/spike3_emu/proofs/bankturnproof.sh` and `tools/spike2_emu/modes/newbuild/bankturnjob.sh` (its set from
`bankset.py`) give a song a 1000 Hz and a 2000 Hz file, fire its request in attract, and match each recording to the
extracted song or a tone, and to the file the runtime logged during that fire.

| build | song | one after another | at random |
|---|---|---|---|
| Fallout LE 0.83 (Spike 3) | `music_cat01_0000`, request 95 | 2 3 1 2 3 1 2 | 2 3 1 3 2 3 2 1 2 3 |
| Deadpool Pro 1.16 (Spike 2) | `music_cat16_0000`, request 63 | 1 2 3 1 2 3 1 | 1 2 3 1 3 2 1 3 2 1 |

Every fire was the file the runtime named. A Write's grow of the Fallout card's own `image-sc01.bin` (`plan_sounds`) went
from 2 records to 4; extracted again, the song is sample for sample the original, the two files follow it, and
`music_from_card` gives them back to `music_cat01_0000`.

Request numbers move between builds: bank 1's first sound id is request 65 on Fallout LE 0.82 and 95 on 0.83. Read it
off that build's `sound_requests.tsv`. The game also looks the song up once by itself while it boots, which takes one
turn: the first play after a boot can be file 2.
