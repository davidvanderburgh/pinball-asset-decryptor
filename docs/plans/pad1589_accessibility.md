# PAD-1589: accessibility - color-blind insert colors and spoken scores

David (2026-11-25), idea 7 of the feature survey: no color-blind option and no speech anywhere in the app or on the
card. Spike 2 first; say what Spike 3 can take.

## What is built

Two ticks on the **Play options** tab (Stern Spike 2), each putting a row in the service menu's Custom Code page
(PAD-1382: a spare row, else one of the MORE SETTINGS rows). Neither changes a score, so a card carrying only these
stays on Insider Connected: the mode runtime runs them on its settings-only path (no score gate).

### Color-blind insert colors

- **Presets** (`plugins/stern/accessibility.py` `PRESETS`): red-green (protanopia and deuteranopia) and blue-yellow
  (tritanopia). Each is a hue map: every hue the game lights moves round the color wheel to another, in the same
  order, red and white staying put, the brightest and dimmest channel kept (so the level and every fade the game gives
  an insert stay as they are). Found by search over order-keeping maps (`C:/tmp/PAD-1589/cvd_lab2.py`), scored by the
  smallest CIE76 distance between any two of the colors Stern games light shots in (red, orange, yellow, green, cyan,
  blue, purple, magenta, white) as the Machado 2009 simulation shows them:

  | | as shipped | with the preset |
  |---|---|---|
  | red-green (protan + deutan) | 7.8 | 26.0 |
  | blue-yellow (tritan) | 16.7 | 30.4 |

  A one-color insert has one level and its own lens: it cannot change color and is left alone.
- **On the card** (`pad_mode_runtime.c` "accessibility", `access.cfg` `cvd <preset> <row>`): every tick, each RGB
  insert no mode of ours holds is read as the game shows it (`stock_game_rgb`: the game's own layers, ours left out)
  and, where the preset moves its color, held in the preset's color on a lamp layer of ours over the game's
  (`lamp_paint_as` for `acc_mode`); a color the preset leaves alone (white, grey, dark) goes back to the game. A mode's
  own colors go through the same map where `lamp_write` sends them. The COLOR BLIND row: 0 Off, 1 red-green, 2
  blue-yellow, starting on the project's preset; the runtime reads it every tick, so a change shows at once.
- **Preview**: the Modes tab's Light shows view has a Color-blind switch (Off / Red-green / Blue-yellow) beside Real
  LEDs / All RGB, and the emulator's playfield window draws the same, from one key (`cvd_preview`) in the shared
  playfield state file (`insert_colours.cvd_preview`). While a run's own card recolors (its runtime writes
  `dump/pad_cvd.now` every 2 s, in the emulator only), the window's preview stands down so nothing is recolored twice.
- The same integer maths in four places - `accessibility.remap`, the runtime's `acc_remap`, `cablights.cvd_remap`
  (the window cannot import the app) and `modes_lightshows.js` `cvdRemap` - held together byte for byte by
  `tests/test_pad1589_accessibility.py`.

### Spoken scores

- **The words** (`accessibility.WORDS`, 34: zero to nineteen, the tens, hundred, thousand, million, billion, player,
  points) are made at Write time in the computer's own voice (Windows: System.Speech; macOS: `say`; Linux: espeak-ng
  or espeak, else the tick says why), the voice's silence cut off each end (`trim_silence`: 0.18-0.62 s a word), and
  cached in the project's write cache. No recording ships with the app.
- **On the card** they ride the sound modes' road (`sound_modes` `SPEAK_BASE` 4100 + word: above the co-op sounds,
  below the jukebox, built as files in turn - the carrier's loudness, never cut), each a new record in `image.bin` on a
  carrier of their own (`engine._speak_carrier`: a request the game never plays; Godzilla LE 1.16: request 1251, sound
  idx 1920), listed in `sounds.cfg` as `sword <k> <request> <carrier key> <word key> <ms>`.
- **The runtime** (`access.cfg` `spoken <row> <left>,<right>`): at each ball's end (`on_ball_end`, or a hook of its own
  on a card of these only) it queues "player N <score>" (`acc_number`, the same words as `accessibility.number_words`),
  holds the end of the ball for it (`pm_ball_end_hold`, so the bonus waits; at most 10 s - a nine-digit score is 6.6 s)
  and plays the words one after another on the carrier, the record lookup taking each word's record in turn. A tilted
  ball comes to the ball's end twice (at the tilt and at the drain): the same player at the same score within 30 s is
  said once. In attract, the left flipper button held alone for two seconds says each player's last score; not while
  the start menu is up. SPOKEN SCORES: Off/On, Off to start with; without a row the card says no scores.

## Proof (emulator, Godzilla LE 1.16, `artifacts/PAD-1589/emulator`)

A set built by the app's own `engine.write_overrides` from a project with both ticked (`mkset.py`), run by `job.sh`
and `job4.sh` (rigbatch, x1, muted, hidden); RESULTS.txt there has the detail.

- The game's own colors held as the preset's (`colour-blind inserts: TOP SAUCER shown c00010 for the game's c00000`,
  the same values as `accessibility.remap`), switched live from the real service menu: 1 red-green, 2 blue-yellow
  (yellow ffff00 shown ffe300, blue 0000ff 002bff), 0 the game's colors back. On the wire to the insert boards
  (lamp_watch): with the preset on, reds carry its blue part (MECHA LANE cc0011) and no pure game red was seen.
- Six ball ends of a two-player game, six different scores, each said once and held for (3.7-4.9 s); the left flipper
  held in attract said both players' last scores; every sentence played word for word (`judge.py`: each word a sound
  worker play of request 1251 whose record lookup took that word's record). SPOKEN SCORES Off: the hold says nothing.
- Found on the way and fixed: a tilted ball reaches the ball's end twice (tilt, then drain); the flipper hold ignored
  the row. Godzilla's Action button is recolored like any insert (measured in PAD-2609: 25 s
  of attract at normal speed, a flash every 132 ms, never sent out in the game's own color). A light no layer holds shows
  the game's base slot for it (port `lamp_base`), which the runtime reads since PAD-2609.

## Spike 3 (PAD-1607)

The 64-bit runtime object (`mode64.so`) carries the same section. What a Spike 3 card needed was the Write and the
ports:

- **The gate** (`accessibility.title_refusal`): a Spike 3 title by its 64-bit port, as a Spike 2 one by its own. The
  colors need `lamp` lines with at least one RGB insert (`NO_RGB`, on both platforms: Star Wars ELG, James Bond 60th LE
  and Jurassic Park have only one-color inserts, which the runtime leaves alone, so the tick says there is nothing to
  change instead of doing nothing). The words need a carrier, a request of the game's it never plays
  (`carrier_calls`, `mode_sounds.TITLES_A64`): Star Wars ELG 1.10 only so far (`NO_CARRIER_A64` for the rest).
- **The inserts** (`tools/spike3_emu/s3port.py` `inserts_a64` / `lamp_lines_a64`): read off the 64-bit program's own
  tables - the lamp records (`light_lists`: each fixture's light ids), the LIGHT table (40-byte records indexed by
  light id, the u16 at +26 the light's device, counted from 1; found as the table a GOT slot names whose lights are
  distinct lamps: ELG's at 0x6f5e70), and each device's name, picture (+0x18) and place (+0x2c) - and grouped by
  `lampmap.inserts_of` (RGB by their -R/-G/-B names, the cabinet's lights out). On ELG it gives the proven port's
  66 light ids exactly. The picture is the one giving the most inserts: Walking Dead draws them on
  `TestMenu/picnic_pf` (its "playfield" holds only cabinet lights), Fallout on none. Every Spike 3 port now has its
  block: Fallout 180 (41 RGB; it also holds its toy flashers and a few one-color GI lights, which the colors leave
  alone), Pokemon LE 0.82 / Pro 0.87 90 (identical sets; carried to LE 0.87), Star Wars
  2025 LE 95 / Pro 93, Transformers 89, Walking Dead 96. Shot ties are not read (mask 0): the mode features that
  light inserts stay behind `LAMPS_PROVEN`.
- **The Write** (`spike3_modes.access_wanted` / `spoken_words`, `spike3_menu.access_rows`, `spike3_write`): COLOR
  BLIND and SPOKEN SCORES grow into the program's menu with the other rows (on Attract Mode on ELG and Transformers;
  with the music modes, into `game.pad`'s same grow); `access.cfg` rides the payload; each word is a record appended
  to the game's `image.bin`, keyed beside the carrier's record (after the modes' own sounds, before the music modes'
  files, so no key is taken twice), its `sword` line in `sounds.cfg` (the music modes' file, or one of its own). As
  on Spike 2, a card whose menu cannot take SPOKEN SCORES says no scores.
- **The runtime**: a card of these only took the ball's end from a `ball_end` site, which no Spike 3 port has (they
  end a ball on the bus, `value ball_end_event`): it now takes that event from the dispatch hook (`acc_bus_end`).

Proof (emulator, Spike 3 rig slot 167, hidden and muted; sets built by the app's own `spike3_menu.plan` +
`spike3_modes.plan` and staged as Try it stages them, the grown program put in whole: `C:/tmp/PAD-1607` `mkset.py`,
`run_s3.sh`):

- Star Wars ELG 1.10, spoken scores alone: each of three ball ends said "player N twenty eight thousand six hundred
  twenty" (the 3-player game's scores), every word a lookup of request 135 taking that word's record, and the end of
  the ball held for it (3.3 s) through the bus event (`the ball's end is the game's event 0x34`).
- Transformers LE 0.96, color-blind alone, COLOR BLIND grown into its menu at 0xa8c100 and read there: 12 RGB inserts
  (Right Ramp, Optimus, the Megatron targets ...) shown 7f000b for the game's 7f0000, `accessibility.remap`'s value;
  all 89 lamp lines within the game's 856 lights.

### The carriers on the other Spike 3 builds (PAD-1607, run 2)

Star Wars ELG's carriers came from its Spike 2 build's census; no other Spike 3 build has a Spike 2 sibling. Each
build's carriers (`accessibility.SPEAK_CARRIERS_A64`, kept apart from `mode_sounds.TITLES_A64` so the modes' own
sounds stay off those builds until proven) were picked in two steps (`tools/spike3_emu/proofs/s3carriers.py` `cands`,
`s3soundcensus.sh`, `s3carriers.py pick`; PAD-1727 rebuilt them in the repo from PAD-1607's scratch scripts):

1. Off the card: requests of ONE sound id whose recording is mono, 1.5-2.6 s and named by no other request. On ELG
   that gives 8, among them all five of its census carriers (135 202 201 74 238).
2. A census on the Spike 3 rig (hidden, muted): the card with only its port and the sound log (`soundlog.on` +
   `soundlog.only` in the set: the game runs stock), attract and a 3-ball game with every playfield switch of the port
   pressed in each ball (tilt, slam, trough, shooter, start, coin, service and flipper switches left out): 54-88
   requests played per title. Candidates played there are out; the longest five left are the carriers. Request 24
   (2.52 s on every title, the framework's own) is never one: ELG's Spike 2 census heard it played, a 3-ball census
   does not. A carrier the game does play at another moment still plays its own sound (the words swap its record only
   while one of them is said).

Pokemon LE 0.87 (PAD-1727, its card back in the shared Spike 3 store): the census (`s3soundcensus.sh`, `PROOF=sweep`:
attract, then six balls with every port switch pressed) heard 102 requests, of the candidates 468 and 466, as Pro 0.87's;
its candidates are Pro's request for request, so its carriers are Pro's (469 495 633 524 581).

Its proof found a port fault the spoken scores alone reach: the runtime's carrier priority write
(`pm_sound_priority`) lands in `data sound_requests`, and s3port took the first writable address the sound worker
loads after the request count. On Pokemon LE 0.87 that is a zeroed variable (the game died 1.6 s into boot), on Pro
0.87 another table (memory corrupted quietly). s3port now takes the table the engine's registry names (`{table,
count, 32}`, as `spike3_requests.request_table` reads it); both 0.87 ports are corrected (LE 0x32d3fb0, Pro 0x32c3180),
the seven other Spike 3 builds read unchanged. Rig (PAD-Runtime, hidden, muted; the app's own staged set,
`scripts/proof_pad1727_rig.py`): a 4-player game to game over said every ball's end ("player one four million five
hundred thirty five thousand three hundred thirty", ~4.5 s), and the left flipper held in attract said all four,
every word a lookup of request 469 taking its record.

Pokemon LE and Pro 0.88 (PAD-2016): the census heard 101 requests on the LE and 103 on the Pro; both carry
495 492 521 659 550 (`SPEAK_CARRIERS_A64`). Request 50 is priority 251 in the table, which the runtime's
pm_sound_priority refuses (a carrier must be at most 9, its check byte 0), so `s3carriers.candidates` now drops a
request whose record the runtime would refuse; 0.87's picks are unchanged. Rig (ballsave, slots 155/157): both said
"player one five hundred two thousand eight hundred seventy" at ball 1's end, nine words on request 495.

The Walking Dead Remastered LE 0.95 (PAD-2204): the census (`s3soundcensus.sh`) heard 87 requests; `s3carriers.py
pick` gives 651 830 110 251 104 (`SPEAK_CARRIERS_A64`; 0.92 carries 596 775 83 160 221).

Transformers LE 1.00 (PAD-2204): the census heard 103 requests; `s3carriers.py pick` gives 900 898 874 907 1091,
each 33 above 0.96's 867 865 841 874 1058.

The flipper hold in attract needs the runtime to see the switch edges: Pokemon and both Star Wars 2025 ports have no
`site switch_edge` (PAD-1326), so there `access.cfg` names no flipper buttons and the app says the scores come at
each ball's end only (`accessibility.flipper_hold_ok`).

The flipper hold on Spike 3 needed one more runtime step: a 64-bit program's switch levels are the edge hook's own
record (PAD-1326), filled only once `switch_edge` is hooked, and the accessibility arming called only `edge_arm` (all
Spike 2 needs: it reads the switch table). On the rig the left flipper button was held in attract after a whole game
and nothing was said; the arming now hooks the edges as the handicaps do, and a hold the runtime sees outside attract
says why it was not taken (the mode mask and in-game state).


## Captions (PAD-2337)

This is Stern Spike 2 and Spike 3. The other makers and Spike 1 (PAD-2489) are in `tools/jjp_emu/MODES.md`.

A callout's words on the game's screen while it plays. The words are the project's transcripts
(`core/caption_words.py`), corrected in the app under the Captions option, and written to the card as `captions.cfg`
(`plugins/stern/captions.py`): one line per recording, the recording's 8-byte key, its length and its words. The
runtime learns which request was asked for in the `sound_worker` hook and which recording answered it in
`sound_lookup` 1 to 5 ms later, so a sound with several takes shows the words of the take that played. It draws in a
display-list triple of its own over the modes' one, so a mode's picture and a caption can be up together.

* The service menu's CAPTIONS row turns it on and off while the game runs. It is Off by default.
* A caption goes when the voice stops, whether the callout ran out or another one cut it. Two voices at once: the
  newer one's words show. Words too long for two lines are shown a page at a time over the callout's length.
* A sound the user replaced has no caption until its new words are known; the old words would be wrong.
* mode.log says each one: `captions: shown | gone | replaced | next lines <key> request <n> <ms> "<words>"`.
* Spike 3 too (PAD-2399), from the same runtime code. Write reads each sound's key off the card's own `image.bin`, since
  projects extracted before this change have none saved. The CAPTIONS row goes under Adjustments > Machine Settings >
  Attract Mode, with the other rows this app adds. Star Wars 2025 (LE 0.96, Pro 0.84) and Walking Dead LE 0.92 have no
  spare setting for a row, so Write says so and leaves captions off the card; Try it still shows them, and the later
  builds (0.98 and 0.95) have room.
* mode.log names only the first few captions unless the sound log is on (`soundlog.on`).

## The project's own lamp colours (PAD-2609)

A retheme's own map rides the same layer: `access.cfg` `colors <nine 0xrrggbb>` (core/lamp_colours.py), sidecar key
`lamp_colours`. It is kept as what each of the game's colours changes by, blended round the wheel, so an unchanged colour
comes back bit for bit and red can become white or a dark green (a hue map cannot). While a preset is on it works on the
game's own colours and the map waits. Modes' own colours stay; a rule's light moved to another insert goes through the map.
An insert with no blue light (Godzilla's BUILDING FIRE, and some on Iron Maiden, Rush, Metallica, Sword of Rage and The
Mandalorian) keeps the game's colours: a blue pick would leave it dark. Measured on Godzilla LE 1.17 in the emulator
(lamp_watch, red > teal, yellow > pink, white > amber): every value logged is `lamp_colours.remap`'s, and an insert the game
lights shows the game's colour for one 18 ms tick at most before the layer covers it, as with the presets. The Action
button keeps the game's colours, as with the presets.

### On the other makers and Spike 3 (PAD-2635)

- **Spike 3**: the 64-bit runtime already carried the map, the Write left it out. What was missing is the light under every
  layer: `data lamp_base` / `lamp_base_blink` on all 17 ports, read off each program by `s3port.py lamp_base` (the
  compositor is the one caller of the active list's head getter, the record's first word the base slots, the blink flag
  +0x824..0x834) and written by `lampbase_map.py`. A port drafted later gets them with the lamp layer.
- **The makers with a title.cfg**: one key, `lamp_colours` (`tools/jjp_emu/MODES.md`, "The project's own lamp colours"), used
  where each runtime already recolored for color blind. A mode's own colors stay, a preset wins, no operator row.
- **Alice's Adventures in Wonderland**: the presets reached only a mode's lamps. The three getters the board sender reads
  a lamp's red, green and blue through are taken over now, so the game's own lamps take the map and the presets.
- **Cannot**: the Chicago Gaming remakes, Funhouse 2.0, Spooky's pinHeck titles and Spike 1's Whoa Nellie, Can Crusher, Primus
  and Transformers Pin have only one-color inserts.
