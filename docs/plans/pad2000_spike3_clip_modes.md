# PAD-2000: Spike 3 64-bit program analyser + mode-clip reader

The Video tab's "Played in" (PAD-444) now reads a Spike 3 card. Its game program is a 64-bit
AArch64 PIE, so `stock_scan.program(data)` hands it to `stock_scan64.Program64`, which offers
the same surface `clip_modes`, `clip_files` and `stock_scan_c` use on Spike 2.

## What the 64-bit reader knows

- **Addresses.** Code makes an address as an `adrp` + `add`/`ldr` pair (`KIND_ADRP`). Data
  holds addresses only as `R_AARCH64_RELATIVE` relocations: the file bytes are 0 there, so
  every data pointer is read from the reloc table (`ptr`, `pointers_by_target`). The first
  load segment sits at 0, so a small number looks like an address. A global must therefore be
  at or above the end of `.text` (`thi`).
- **Function starts.** A start is 16-aligned code after a terminator, after nop padding, or
  after a `bl` followed by padding (a noreturn call such as `_Unwind_Resume`). Plain branch
  targets are inner code, except the static initialisers' `b` stubs in `.init_array`.
- **Static initialisers.** GCC puts every file's initialiser together at the start of
  `.text`, so "an initialiser closes its file" only holds in `.eh_frame` order
  (`unwind_records`). There, all 253 of Star Wars ELG's initialisers close a run.
  `clip_files._Graph64` groups files by that order.
- **Initialiser clip lists.** An initialiser builds a `{char*, u16}` list on the stack and copies
  it into a global, or passes it to a constructor whose `x0` is a global. The list's mode is
  the mode of the non-initialiser code that alone makes the global's address
  (`_Owners.of_init_ref` / `of_global`, nearest within 4 KB).
- **C++ class model.** Vtable slots start at +16, with 8-byte pointers. Mode classes come from
  the mangled `cmode_*` names, as on Spike 2. The singleton-rule fallback is Spike 2 only.
- **Plain-C titles** (AC/DC, The Walking Dead):
  - `AUD_`/`FG_` name arrays come from runs of relocated slots 8 bytes apart.
  - Flag writers are `ldrb` reg + `orr`/`bic` + `strb`.
  - Display-layer classes named for modes (AC/DC's `BDL*Mode*`) own their own code.
- **Audit ids are not name positions on 64-bit.** The descriptor record is three 8-byte
  words: {table pointer, count, element size 48}. Each 48-byte entry's `+0x20` word is
  `id << 16 | type`, so the id is the u16 at `+0x22` (Walking Dead: the 100th name,
  `AUD_SCORE_HISTO_2`, is id 89). Reading positions as ids put Riot clips on the
  BICYCLE_GIRL mode.

## Results on the library (D:/Pinball/images/Stern/spike3)

| Title | Clips | Named in code | Owned by a mode | Modes |
|---|---|---|---|---|
| AC/DC Remastered 0.87 | 186 | 105 | 38 | 25 |
| Fallout LE 0.82 | 1072 | 786 | 235 | 31 |
| Pokemon LE 0.82 | 263 | 207 | 115 | 26 |
| Pokemon Pro 0.87 | 281 | 219 | 106 | 26 |
| Star Wars LE 0.96 | 1040 | 911 | 798 | 60 |
| Star Wars Pro 0.84 | 778 | 667 | 554 | 46 |
| Star Wars ELG 1.10 | 670 | 555 | 5 | 2 |
| Transformers LE 0.96 | 1282 | 995 | 280 | 32 |
| Walking Dead LE 0.92 | 351 | 270 | 156 | 17 |

**Accuracy check.** For each owned clip, the clip name's words were compared with the mode
name's words:
- Clip name shares a word only with its own mode: Fallout 159, Star Wars LE 435, Star Wars
  Pro 331, Transformers 233, Walking Dead 46, AC/DC 3, Pokemon 7 each.
- Clip name shares a word with some other mode: sampled by hand. Every sample was right, and
  the shared word was a character in both (Ben Kenobi clips in Obi-Wan missions; Cloud City
  duel clips in "I am your father").
- Star Wars ELG owns almost nothing, as on Spike 2 (6), because its modes are data-driven.

## Decisions

- **A mode can own its copy of a shared clip on Spike 3 too** (`own_clips = True`). The
  Spike 3 Write runs the Spike 2 own-clip step (`spike3_write.own_clip_jobs`). It retargets
  that mode's name references to a copy appended in a new read-only segment
  (`stock_scan64.retarget_writes`: adrp+add page/imm12, or a RELATIVE reloc addend), adds
  the copy to the bank, and puts the program, `scene.radium` and the new asset on whole.
  A reference it can't move is refused with a reason, and that mode keeps the shared clip:
  an `adr`, an add on another register, or an adrp page shared with another pair. On the
  nine library programs, 117 of the 119 shared-clip copies can be made (AC/DC 9/10,
  Transformers 19/20, every other title all of them). The written card reads back with the
  copy played only by its mode, on AC/DC, Pokemon LE and Walking Dead.
- **Proven on the rig** (Walking Dead LE 0.92, s3proof `sweep`, 4 balls, every switch 3 times
  a ball). The Write step (`own_clip_jobs`) gave PRISON_ATTACK its own copies of five Prison
  Multiball clips, and the game opened the copies 6 times and the originals none. A Spike 3
  run needs `--bus`: without it the game decodes video itself and segfaults in the GL bridge
  (exit 139), on stock cards too. A clip can also be played by a scene in its bank rather
  than by a name in the program (Walking Dead's GeneralScoreAward_3seconds). Those plays
  keep the original whatever the program names, as on Spike 2.
- **No "Not played by the game" list on Spike 3.** AC/DC's display layers play clips its
  program never names (Hell's Bells total, the combo award). "Nothing names it" is
  therefore no proof that a clip never shows.
- **Sounds are read by `clip_sounds64`.** It finds the sound worker through its GOT slot and
  follows the request id through register copies and stack slots. Light shows, static facts
  and moments still read 32-bit code only.
- Co-op, handicaps and stock mode tables on Spike 3 are separate tickets.

## Tests

`tests/test_pad2000_spike3_clip_modes.py`:
- the decoder against capstone on random words;
- logical immediates;
- the Video tab's shared-clip rows;
- adrp+add retargeting (against capstone) and the three refusals;
- own-copy plans on AC/DC and Fallout, and a Spike 3 Write on Pokemon LE giving one mode its copy;
- clip sounds on Fallout and AC/DC;
- library-gated checks: name-confirmed clips on six titles, Walking Dead's audit ids, and
  `read_card` on AC/DC.

`tests/test_pad1998_spike3_mode_tabs.py` now pins that the Video tab reads a Spike 3 card.
