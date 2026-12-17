# PAD-2136: your photos, clips and text cards in attract on JJP, Spooky and Pinball Brothers

David (cross-maker parity): Stern games get the Attract tab (plugins/stern/attract_items.py,
`portattract`, attract.cfg), which puts the owner's photos, clips and text cards between the
game's attract screens. JJP, Spooky and Pinball Brothers games should get the same.

## What it does

Three title.cfg keys, read by every runtime that can show them:

- `attract_item`: a line each, up to 16, played in order.
  - `<file> [seconds]`: a picture (6 s by default) or a clip (to its end) from the mode folder.
  - `text [seconds] <line>|<line>`: a text card of up to 6 lines, 6 s by default.
  - Seconds are 1 to 600.
- `attract_every`: how often a round plays while the game is in attract. 5 to 3600 s, 60 by default.
- `attract_champions = off`: leaves our modes' champion score tables out of attract. JJP only,
  as only JJP has champion tables of ours in attract.

Items play full screen on black. A flipper button, the game leaving attract, or a menu takes an
item down at once.

Stern's route doesn't port. Stern slots items between named attract pages in the game's own
attract list. These games have no such list we can edit, so ours plays as a round on a timer
over the game's attract instead.

## Where the owner changes them

The Attract tab, which now shows for JJP, Spooky and Pinball Brothers cards (behind the same
preview switch as the Modes tab). It has a page of its own for these makers:
- Add pictures or clips. A picked file is copied into the title's mode folder. When the game
  can't play its format, a picture is made into a PNG (PIL), and a clip is made into the title's
  clip format (webm, ogv or mp4) with ffmpeg.
- Add a text card, edit its lines, set seconds, move up or down, take off.
- How often a round plays, and (JJP) the champions switch.
The shared helper is `plugins/jjp/maker_attract.py`. The checkers are `mkjjpmodes.py` and
`mkspkmodes.py`. A mode folder with attract items alone is a valid build.

## Runtimes

- JJP: `tools/jjp_emu/jjp_attract.c`, included in jjpmodes.c. Hand-parses numbers: sscanf and
  strtol bind to glibc 2.38 `__isoc23_*` symbols the game image lacks.
- Pinball Brothers: `tools/padvm/pbmodes.h`, staged by `mkpbmodes.py`; padvm_pbio.so rebuilt.
  The game has no known service-menu flag, so any coin-door button keeps items away for 600 s.
- Spooky: P-ROC (`padmodes_proc.py`), Unity (`PadModes.cs`, the six PadModes.dll rebuilt) and
  Godot (`pad_modes.gd`). Unity has no service-menu signal, so any coin-door button holds the
  rounds off for 300 s. P-ROC draws clips through a new `_fit_layer`: the game's own scaled layer
  showed a clip smaller than the screen zoomed in and cropped. Unity times rounds on the wall
  clock, as the game clock jumps while a title loads.
- Not carried: pinHeck titles (a dot-matrix display run by its own chip, no files to show) and
  Alice Cooper (its screen is a separate player). The checker says so in plain words.

## Collisions with PAD-2137 to 2139

- JJP: no new rows, no capability bit. The draw chain gains one `else if (at_up)` branch, and
  `ts_frame` checks `at_champions` / `at_cur`.
- PB: two fields appended to the shared struct; the magic stays 0x504d4435u. A later ticket
  that rebuilds padvm_pbio.so must keep `att_ok` / `att_press`.
- Web UI: the Attract tab's gate in `window.py _gate()` grows the three maker capabilities.

## Proven (muted, hidden emulator rigs)

- JJP, Godfather 02.03: `attract items: 3, a round every 10 s`, then the picture (1280x720),
  the text card and the clip each up and down in turn (the clip: "the clip ended"), and the next
  round 10 s later, when the left flipper button (both its switches held 0.5 s) took item 1 down
  at once. A single switch press is not the cabinet button to the game.
- Pinball Brothers, Queen 2.1G: picture 5 s, clip to its end, a three-line cyan text card,
  rounds every 10 s; the left flipper took item 1 down; Enter (coin door) and Start took it down.
- P-ROC, Rick and Morty: picture, clip (`intro.mp4 5`) and text card each up and down in turn;
  round 2's picture taken down by a flipper.
- Godot, Looney Tunes: picture "its time", clip "the clip ended", text card; a flipper took the
  item down the same second; starting a game took it down ("the game left attract").
- Unity, Halloween 78 (rebuilt DLL): round 1 exactly 10 s after load; clip "the clip ended";
  a flipper and a game start each took an item down. The other five DLLs were built, not run.

Fixed here too: P-ROC mode videos (PAD-1420) went through the same scaled layer, so a mode
video smaller than the screen showed only its top-left corner, zoomed in. They now go through
the same fit as attract clips. Proven on the Rick and Morty rig: a 640x360 and a 1280x720 mode
video both fill the screen (rig_proc_modevideo_before/after.png).
