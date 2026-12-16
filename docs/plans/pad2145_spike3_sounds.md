# PAD-2145: sounds in turn, attract flipper sounds, shot sounds and the jukebox on Spike 3

Phase 3 of the 2026-12-14 parity survey. Before this ticket, `spike3_music.LEFT_OUT` had four parts of the sound pane
that a Spike 3 Write dropped with a log line. Where each one stands now:

| part | Spike 3 | titles |
|---|---|---|
| sounds in turn, sounds at random | **goes on** | all twelve ported programs: AC/DC Remastered 0.87, Fallout LE 0.82, Pokemon LE 0.82 / 0.87 / 0.88, Pokemon Pro 0.87 / 0.88, Star Wars 2025 LE 0.96 / Pro 0.84, Star Wars ELG 1.10, Transformers LE 0.96, Walking Dead Remastered LE 0.92 |
| attract flipper sounds | **goes on** | the same, but AC/DC Remastered 0.87: no request of it can carry them (every one of a single sound named by no other is stereo; `s3carriers.py cands` finds none), so it says so |
| a music mode's own files in turn | **goes on** | the titles that take music modes (`spike3_music.PROVEN`) |
| sounds on shots | left out | none: no Spike 3 port names the game's mode objects (`block_obj_`, `mode_slot_active`), and the runtime's "is this mode running" call (`gms_active`) is a 32-bit virtual call |
| jukebox | as on Spike 2 | Beatles 1.29 only (`jukebox.TITLES`); every Spike 3 title gets the same "not offered" sentence other titles get |
| Advanced: loudness row, Profile vs stock | **goes on** | all Spike 3 projects. The codec levers (head / tail block, previews, slot seed, idx experiments) stay Spike 2's: Spike 3 sounds are PCM |

Music modes still stay off the four programs whose menu has no setting the game stopped using (Pokemon LE 0.82,
Star Wars 2025 LE 0.96 / Pro 0.84, Walking Dead Remastered LE 0.92). Sounds in turn and attract need no menu row, so
those programs take them.

## How it is built

- `spike3_sounds.turns` appends each turn file to its sound's own container (`image.bin` or a music bank), with a free
  key beside the slot's record (`spike3_write.free_key` / `free_param2`), and writes `turn k slot file` lines keyed on
  the 8-byte record keys. A `random` line makes a sound pick among its files at random.
- A music mode's own files in turn are keyed on the mode's record (the `mswap` target). The runtime's lookup hook now
  runs the turns after `msw_lookup` takes the mode's record (pad_mode_runtime.c, `on_sound_lookup`). If the mode has
  no file of its own on that sound, the Write leaves those turns out and logs why.
- `spike3_sounds.attract` puts the attract files on a carrier: a sound request the game never plays
  (`accessibility.carrier_calls`) whose slot is not in use by a replacement, a turn or a mode. It adds one quiet
  record. The flipper buttons come from the program (`sound_modes.flipper_buttons`).
- `sound_modes.attract_refusal_a64` gates attract on the port carrying `switch_edge`, `sound_lookup`, `sound_play`,
  the switch-record reads and `mode_mask`, plus a carrier.
- The Audio tab's Advanced dialog offers "Normalize each replacement to full scale" on Spike 3 (what
  `spike3_write._level_to_stock` does with the match off). Before, it offered Spike 1 / SAM's "Keep each replacement's
  own level", which Spike 3 never did. Profile vs stock keys its rows by folder and idx: a Spike 3 project has one idx
  numbering per sound container.

## Proof

Spike 3 rig, hidden and muted, `--bus --bridge`, 420 s each, Try it sets of scratch projects built by the real plan
(`spike3_modes.plan` + `stage_try_it_sounds`), PROOF=edge (attract flipper buttons, then a game with shots and the
flipper buttons), the sound log on (2026-12-16):

- Pass 1 put the turns on evenly spread slots: every one was looked up once at boot and never in play, so pass 2 logged
  every record each game plays (`sound key` lines) and pass 3 put the turns on four of the most played.
- Sounds in turn and at random: Fallout LE 0.82, Transformers LE 0.96 and Pokemon Pro 0.88 each cycled their turn
  sounds in play, `file 1 of 3 plays`, `file 2 of 3`, `file 3 of 3`, then 1 again (Transformers' most played: 8, 7, 7
  times), the two random ones logging `(at random)` picks.
- A music mode's own files in turn: Fallout with `force 2` (music mode 2 whatever the setting says): `record
  4800022002006042 plays mode 2's, 4800022002007042`, and that mode record then turned `file 1 of 2`, `file 2 of 2`.
- AC/DC Remastered 0.87 (sounds in banks `image-sc01..19.bin` beside `image.bin`; COINS=4, ATTRACT_WAIT=90): the
  same two passes, its four most played sounds (idx 705, 648, 328, 420, 8 plays each) cycling `file 1, 2, 3 of 3`
  three times over, 17 `(at random)` picks.
- Attract flipper sounds: all three, `switch 24 pressed in attract - file 1 of 2 (400 ms) on request 1296`, the next
  press file 2 (Fallout; Pokemon Pro on request 495, Transformers on 867, where the game's own press sounds, requests 9
  and 11, played the silence). Pokemon Pro needs ATTRACT_WAIT=60: at 20 s it is not in attract yet.
- Every pass also ran on the merged build (main at v1.844.0, mode64.so rebuilt): the same cycles, the mode 2 swaps
  and the attract presses on all three.
- The rig: with other tickets' Spike 3 rigs up, s3run's 5 s wait for the switch bridge's pty failed three runs
  running (`s3bridge made no pty`); main's PAD-2186 raised it to 30 s, which the merge took.

