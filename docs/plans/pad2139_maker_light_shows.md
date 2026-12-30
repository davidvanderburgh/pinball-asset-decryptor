# PAD-2139: light shows on JJP, Spooky and Pinball Brothers

## Goal

Bring Stern's Expression lights tab and its cabinet light shows to the other makers' games (on JJP the page is "Hot rails", JJP's name for its cabinet light strips), and give a show the
same look on every runtime.

## Shape

- **The tab.** `webui/tabs/lights.py` opens for JJP, Spooky and Pinball Brothers projects. `maker_lights.py` lays
  out the title's cabinet lights from its port, offers the port's songs and the project's own audio, and saves
  `lights.show` in the title's mode folder. It has no stock shows and makes no recordings, because those are read off
  Stern's game code. It plays light by light patterns, and recordings that come in a file from a Stern project
  (PAD-2688).
- **The file.** `lights.show` holds plain lines: `light <lane> <side> <u> <name>`, `show <loop> <name>`,
  `song <key>`, and the steps (`blades|speakers <fx> <ms> <a> <b> <rate> <blend>`). A song key is the file's stem in
  lower case, without `se_`. A lane whose two sides run apart (PAD-2675) has a `split blades|speakers` line, and its right side's
  steps are `blades_r` / `speakers_r` lines. Light by light patterns are `rec` and `recmap` lines and `rec` steps, and
  their files are in `cab_rec/` beside it (PAD-2688; `tools/jjp_emu/MODES.md` has the format).
- **The rows.** `maker_lights.layout` names each row of lights (`cabinet_left_rail_1`, "Left rail, row 1") for the light by
  light editor and for an AI, and gives it a height `v`. A pattern of another cabinet goes on row by row
  (`cab_rec.source_map`); one of the same cabinet plays light for light.
- **The patterns.** `tools/jjp_emu/lightshow.h` holds Stern's CAB FX arithmetic in C. `lightshow.py` (Spooky P-ROC)
  and `LsCore` in `PadLights.cs` (Spooky Unity) port it, and `tests/test_pad2139_maker_lights.py` checks that all
  three give the same colour for every light at every moment.
- **The players.**
  - JJP: `jjp_lights.c` in jjpmodes. A show starts when `sg_start` sees its song start, and it paints the lights on
    the runtime's lamp layer.
  - Spooky P-ROC: `LightShows` in `padmodes_proc.py` wraps `play_music` and paints LEDs through the game's
    controller.
  - Spooky Unity: `PadLights.cs` watches the music sources' clip names and paints with the lamp glue.
  - Pinball Brothers: `pb_lights.h` wraps `Mix_LoadMUS` and `Mix_PlayMusic` in pinprog and paints through
    `lamp_colors` and `lamp_set`. `mkpbmodes` adds `lampid` lines for the lamp numbers.
- **The builders.** A folder with only `lights.show` builds a card for each maker.

## Not carried

- Spooky Godot and pinHeck titles have no cabinet strips, so the tab says so.
- JJP titles without cabinet lights (Wonka and others) are refused in words the same way.

## Proofs (muted, hidden)

- JJP Godfather 02.03, booted as a CE: 449 of 449 lights, and the show runs on `bg_playerselect`.
  `tools/jjp_emu/proof/pad2139/lights.sh`.
- Pinball Brothers Predator 1.0.1: 94 of 94 lights. The show runs on the game's own song and lights the FAST LED
  boards in its colours. `tools/pb_modes/proof_pblights.sh`.
- Spooky Alice Cooper 1.1.0.5 (P-ROC): 6 of 6 backboard LEDs. The show follows the game from "foyer" to
  "base-music-bgm". This run caught a bug: the music wraps shared one closure, so every call went to
  `fadeout_music` and ball start crashed. `tests/test_pad2139_maker_lights.py` now pins it.
- Spooky Beetlejuice 2026.09.15.11 (Unity): 4 of 4 backboard lights. The shows follow the attract, ball-1 intro
  and base-mode clips, and give the lights back at each change.
