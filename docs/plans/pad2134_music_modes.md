# PAD-2134: music modes and sound options on JJP, Spooky and Pinball Brothers

Stern Spike 2's Audio-tab sound features (music modes and their loudness rows, sounds in turn or at random, sounds on
shots, attract flipper sounds, the jukebox) ported to the makers whose games carry PAD's mode runtime. The Audio tab
and the project record (`sound_modes` in `.staged_changes.json`) are Stern's; what is new is the shared Write
(`plugins/mode_sounds.py`) and a sound swap in each runtime.

## The path

1. Audio tab: `sound_modes_offer` per maker (`mode_sounds.offer`). The offer's `picks` names what picks the music
   mode on that machine, `shot_switches` / `shot_modes` come from the title's port report, and `jukebox_mark` adds the
   row menu's "Plays jukebox songs" tick (the sidecar's `jukebox_music`). JJP and PB titles are guessed from the
   project's sound names (`guess_label`, at least 3 matching a port); Spooky's from the extract (`label_for_extract`).
2. Write: `mode_sounds.sync` converts the chosen files into the title's mode folder as `sounds.cfg` + `sounds/`
   (each slot's own format, levels baked in, cached by md5). The grammar is in `tools/jjp_emu/MODES.md`.
   - JJP: `mkjjpmodes` carries `sounds.cfg`; a build with sounds and no modes is allowed.
   - Spooky: `mkspkmodes.pad_files` packs `modes/sounds/`; pinHeck puts the wavs on the card beside the PRG.
   - PB: `mkpbmodes` copies them into `pad/vm/` and writes `sndshot` lines for shots.
3. Runtime: JJP `padsounds.h` (jjpmodes.c), PB `pbsounds.h` (padvm_pbio.so), Unity `PadSounds.cs`, Godot
   `pad_modes.gd`, P-ROC `padmodes_proc.py`, pinHeck `padsounds.c` + a `link_send` trampoline in `padheck.c`.

## Decisions

- MUSIC MODE 1 is the game's own sounds and the default, as on Stern; pinHeck, with no operator page, bakes it from
  title.cfg `musicmode` and defaults to the person's first mode.
- The jukebox is offered on every title: the person marks the game sounds it plays in place of, all in one pool.
- No gain line in the cfg: levels are baked into the files, and the LOUDNESS rows move a whole mode.
- Left out, with the reason on the Audio tab: pinHeck attract flipper sounds (the buttons are shift-register bits)
  and mode-tied shots on pinHeck; Unity sounds played with PlayOneShot; Ogg on Godot.
