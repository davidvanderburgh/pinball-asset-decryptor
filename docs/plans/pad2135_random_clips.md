# PAD-2135: random clips on JJP, Spooky and Pinball Brothers

Stern's random clips (`plugins/stern/clip_variants.py`, PAD-446) ported to the makers whose games carry PAD's mode
runtime. The Video tab, the project record (`video_variants`) and the conversion (`clip_variants.stage`) are Stern's
unchanged; what is new is where the extras go and what picks them.

## The path

1. Video tab: `video_variants_offer` per maker (`plugins/mode_clips.offer`). JJP refuses `system/` clips; Spooky
   refuses by engine (`spooky/custom_modes.clips_refusal`).
2. Write: `mode_clips.sync` converts the extras into the title's mode folder (`clips.cfg`, `clips/`).
   - Spooky: the Write packs the modes into the update itself (`mkspkmodes.pad_files`, not pinHeck).
   - JJP: `mkjjpmodes.folder_files` carries them; the Modes tab's disc/stick build, which now allows clips alone.
   - PB: `mkpbmodes.build_cfg` copies them into `pad/vm/`; `video_modes` packs the `clips/` sub-folder.
3. Runtime: `tools/jjp_emu/padclips.h` (suffix match, shuffle bag, 1.5 s sticky answer) in `jjpmodes.c`
   (`avformat_open_input`), `padvm_pbio.c` (open hooks) and `padunity.c` (GOT patch of the open family);
   `padmodes_proc.py` `hook_clips` (Rick and Morty); `pad_modes.gd` `_clips_join` (Looney Tunes: picks when the player joins and
   again each time it is hidden, since the attract player joins only once per boot).

## Decisions

- The bag runs on across games (not refilled per game), as a runtime with no game-start hook in every engine can.
- The JJP and PB Write only stage the clips; they reach the machine with the Modes tab's build, and the Write log
  says so (the label comes from the card; PB's ISO route has no label and only warns).
- pinHeck titles draw clips from the board's own program, and Alice Cooper's screen is a separate Unity player: both
  refused with the reason on the Video tab.
