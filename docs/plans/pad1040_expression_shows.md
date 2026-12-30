# PAD-1040: expression light shows (the cabinet's blades and speaker lights)

BEN (Discord): "Is there a way to read the expression lighting? Ultimately if songs are swapped out, the expression
lighting is no longer in sync with the replaced audio track. An example game would be Led Zeppelin."
David (2026-11-07): "We should have an expression light show creator just like the playfield light show creator."

## What the games do

- The cabinet's **expression lights** are lights of the game's own light table, like inserts: Led Zeppelin LE 1.22
  names 96 blade pixels `EXPRESSIVE LIGHTING L 1..48` / `R 49..96` (lights 128-415, I/O group 1 = node 2 "Cabinet
  Lights", G-R-B channels, bottom up) and 23 speaker pixels `SPEAKER 1..23` (lights 431.., group 6 = node 7). Each pixel
  is one RGB lamp (kind 2) of the lamp table. Every title with blades names them the same way (PAD-500).
- The port's `lamp` lines leave them out (`lampmap.inserts` keeps only the playfield picture's), so no mode could
  touch them.
- Led Zeppelin's `ExpressionLights` singleton picks a cabinet show by the SOUND being played ("Expression Lights
  sound effect out of range" is one of its errors). A song replaced in the Audio tab keeps its request, so the game
  plays the old song's cabinet show over the new music: BEN's report.
- The operator's own way out: EXPRESSION LIGHTS MODE (`AD_EXPRESSION_LIGHTS`, 0-6, default 3; MATCH MODE COLOR,
  GENERAL ILLUMINATION, USER SET COLOR, ALL / REMIX / ORIGINAL SHOWS) and CUSTOM EXPRESSION LIGHTS RED/GREEN/BLUE.

## The design

1. **Ports** carry the cabinet's lights as `cablamp <R,G,B> 0 <name>  # ..., at X,Y` lines (`lampmap.cabinet_lines`),
   placed on the CABINET drawing (0-300 x 0-600, the playfield's range): the left blade down x 12, the right down
   x 288 (pixel 1 at the bottom), the speaker ring at the top.
2. **The runtime** keeps them after the inserts (CAB0 = 256, up to 160) on the same lamp layers, so holding one covers
   the game's own show exactly as an insert hold does (`pm_cab_count/at/xy/paint/release_all`).
3. **Song shows** (`cabshow.cfg`, beside the runtime like idle.cfg / coop.cfg): shows of steps, each tied to a sound
   request. When the sound worker takes that request the runtime starts the show from its first step; it runs while
   the sound plays (and to its length), every cabinet light held, then hands them back to the game.
4. **The engine** is the runtime's own, made for strips: each light's place on its strip (0 bottom .. 1000 top; the
   speaker ring by its angle). The app's preview runs a JS mirror of it, integer for integer, kept equal by a test.
5. **The creator**: the playfield creator's shape (shows list / the preview / steps on a timeline), on a drawing of
   the cabinet, with the song's waveform under the timeline so a show can be cut to the music.
6. **Reading the game's own**: the emulator records the cabinet's lights while a song plays (padled node strips), so
   the game's own show can be seen and used as the start of a new one.

## Status (2026-11-07)

- [x] ports: `cablamp` lines on every shipped port with a cabinet (52 changed, recipes rebuilt, portgen REVISION 10:
      drafted and derived ports read them off the target's own tables)
- [x] runtime: the cabinet range, `pm_cab_*`, song shows (`cabshow.cfg`), the strip engine ("CAB FX"), `cab_show` in
      mode files; armed before the score gate ("only"): a card of shows alone stays on Insider Connected
- [x] the app: the Expression lights tab (lights.py / lights.js / cabfx.js), not behind the mode maker's preview;
      Write puts cabshow.cfg on the card with each show's song as the sound ids that start it (engine
      `_cab_sids_for_build`)
- [x] Make it from the song (cab_auto.py): beat, bars, sections and drops, steps on the bar lines in three styles
- [x] emulator proofs (Led Zeppelin LE 1.22): a mode's show over the game's own on all 96 blades and 23 speaker
      lights (proof 2); the game's own sound 307 starting the card's show on a card with no modes and its end handing
      the lights back (proof 3); the build mapping that song's slot 156 to sound 307 (C:/tmp/PAD-1040/sids_check.py)
- [x] in step with the song (David: "how are we ensuring it is synchronized ... interruptions, song or mode changes"):
      the show's time is the song voice's played-sample count (voice +12, 44.1 kHz, every port's layout; probed on
      LZ LE 1.22 and Rush LE 1.19); proven held / let go / stopped / replayed (C:/tmp/PAD-1040/probe/sync_probe.c,
      job_sync.sh). Not seen: a song the game itself resumes part-way (followed from where its voice starts)
- [x] two speaker rings, left and right (David), in the ports, the runtime's sides and the editor's drawing
- [x] the game's own shows (PAD-1063, BEN: "does the existing Stern expression lighting patterns show up?"): not
      recorded but READ - Led Zeppelin and Rush keep each song's show as frames in the program (cab_stock.py); the
      tab lists them, plays them and makes one a show of the project's, whose `game` steps the runtime plays from the
      game's memory (MODE_SDK.md "The game's own shows")
- [x] a song of the game's own music banks (PAD-1414; Rush, Foo Fighters, Metallica, Deadpool, D&D, John Wick, Bond
      1.06 keep their licensed songs in `image-scNN.bin`): the tab lists `music_catNN_NNNN` on every card (a show's
      slot `sound_modes.bank_slot_key`, below zero), and `_cab_sids_for_build` reads the bank's sound ids that start
      the song (`NN << 16 | n`) through the game's own bank loader on the emulator (`engine._game_banks_read`, shared
      with the music modes: a bank read once per build, ~24 s). The runtime needed nothing: it matches whole 32-bit
      ids in the request lists. Proof (2026-11-19, rig 1, hidden, muted, 4x): the real Write of a Rush LE 1.19 project
      tied show B01R0 to bank 01's song as sound 65536 (0x10000); on the rig the runtime hooked 1 request, request 89
      started the show, it followed the song's voice from 0.01 s in, and stopping the song ended it and gave the 119
      cabinet lights back (C:\tmp\PAD-1414: write_rush.py, job_cab.sh). Tests: tests/test_pad1414_spike2_bank_song_shows.py.
- [x] Spike 3 (PAD-2150): AC/DC Remastered 0.87 keeps 21 song shows as 64-bit rows (`songs <table> <rows> <pixels>
      <ids> <n>`, the request ids in a list of their own); the tab lists and plays them and the runtime plays a `game`
      step from them. The outer strips are in no frame: the game copies inner pixels there (L-OUT 97..120 = pixels
      0..23, R-OUT 121..144 = pixels 95 down to 72), proven on the rig. Fallout keeps seven shows in a shape of its
      own (PAD-2643: `songs <table> 7 184` + `songreq`, the outer strips and speakers in the frame). The other Spike 3
      titles keep no shows.

## Light by light patterns (PAD-2683)

A pattern is a cab_rec file (`PADCREC1`: period, frames, lights, then RGB for
every light of every frame) whose .json says `"kind": "pattern"`. The `rec`
step plays it, as it plays a recording. Its line in cabshow.cfg is

    <lane> rec <ms> <index> <again> <from ms> <blend>

`again` 1 starts it over until the step ends; 0 is dark after its last frame.

- `cab_stock.bake` runs one of the game's own shows into frames, and
  `lights_model.js` `bakeStep` does it for a step in the page.
- `cab_patterns.py` names the lights: speaker light 1 is at the top and they
  go clockwise, blade light 1 is at the bottom. An AI's frames are read there.
- `lights_model.js` is the editor's model (paint, copy, paste, time in and
  out, undo) and has no page in it; `lights_frames.js` draws it.
- Always the open project's own lights: a pattern or recording of another
  cabinet is fitted first, and saving makes a new pattern.
- Jersey Jack, Spooky, Barrels of Fun and Pinball Brothers play them too
  (PAD-2688): `docs/plans/pad2139_maker_light_shows.md`.
