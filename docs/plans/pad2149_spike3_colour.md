# PAD-2149: per-file colour and the emulator colour preview on Spike 3

David's parity survey (2026-12-14): Spike 2 shows a project's color profile on the
machine through its game program's GLSL shaders (plugins/stern/shader_profile.py),
which is what lets each picture and clip carry its own profile and lets the
emulator preview the machine's screen. Spike 3 baked the profile into replaced
files only, and the Color tab's "See it in the emulator" refused Spike 3.

## What changed

- **The Spike 3 game program gets the corrected shaders** (`shader_profile.patch64`).
  The program is a 64-bit AArch64 PIE with Radium's fragment shaders as plain text
  in `.rodata`. Same-size, in place:
  - The corrected shader text goes into the all-zero gap between the end of the
    first PT_LOAD (read-only, offset == vaddr) and the next segment's page.
  - LOAD0's filesz and memsz are stretched over it.
  - Each shader's references move to the copy: adrp+add pairs and RELATIVE rela
    addends, found by `stock_scan64.reference_census`, checked by
    `retarget_check` and written by `retarget_writes`.
  - A record (`PADCP64`: the original bytes of every rewritten word, plus the old
    LOAD0 sizes) lets `unpatch64` give back the stock program byte for byte, so a
    rebuild always starts from stock.
  - No new program header is needed, so it does not clash with
    `menu_settings._wide_append_segment`.
  - `profile_in` and `tunable_in` read the result as they do on Spike 2.
- **Where it runs.** `spike3_write._colour_pass`, after the stock-words pass:
  - on a written card: `spike3_settings.colour` with `_patch_in_place`
  - on Emulate's override set: the copy-on-write volume, via `_patch_programs`

  A project with only a profile, and nothing else changed, is no longer "nothing
  to write".
- **Per-file colour.**
  - `colour_profile_on_display()` is True on Spike 3, so the Video and Images
    tabs show each file's own profile and "Save clips with their color profiles".
  - `_colour_baked_videos` bakes only a clip with its own profile. The project's
    profile now reaches the screen through the shaders, as on Spike 2.
- **Emulator preview.**
  - The Color tab's refusal is gone.
  - The Emulate tab's machine screen reaches a Spike 3 run: `PAD_SCREEN_GLSL` goes
    through `spike3_launch_cmd --screen-glsl`, then `s3launch.sh`, then `s3run.sh`,
    to padglhost.
  - Emulate's "Stock colors" tick shows on Spike 3 too. It leaves the profile out
    of the override set (`colour_profile.forced(False)`).
- **Auto-walk of Guided Setup** (`s3press.py`). It found the highlighted row by its
  cyan colour, which a black-and-white profile turns grey, so it never walked.
  - The Guided Setup title plus a frame with no colour at all now counts as
    Guided Setup.
  - BACK puts it on Save & Exit, so the walk SELECTs there blind.

## Titles

Override sets built with "Black and white" on the newest library build of every
Spike 3 title. The shaders corrected are listed per title.

| Title | Shaders corrected |
|---|---|
| ac_dc_remastered 0.87 | 11 of 13 |
| fallout_le 0.82 | 12 of 14 |
| pokemon_le 0.88 | 11 of 13 |
| pokemon_pro 0.88 | 11 of 13 |
| star_wars_2025_le 0.96 | 9 of 10 |
| star_wars_2025_pro 0.84 | 9 of 10 |
| star_wars_elg 1.10 | 9 of 10 |
| transformers_mtmte_le 0.96 | 9 of 10 |
| walking_dead_remastered_le 0.92 | 9 of 10 |

The shaders left out are never drawn:

- **The solid debug fill.** It has no precision line and is not a picture shader.
- **AC/DC, Fallout and Pokémon: an ES3 batch shader pair.** Neither half has a
  reference anywhere in the program: no adrp, no rela, no raw pointer.

An older build (pokemon_le 0.87) has less room in the gap (8 of 10, one "no room").
That shader is drawn as built, and the build log says so.

## Rig proof (muted, hidden, real library cards)

- **AC/DC 0.87.**
  - Stock run: full colour in attract.
  - Black-and-white run: every frame through Guided Setup and attract has zero
    chroma (champion pages, credits).
- **Pokémon LE 0.88.**
  - Attract (including the playfield video) and a started game (the region map)
    have zero chroma in every frame.
  - Pokémon's screens drawn by Godot 4.4 go through the same final shaders.
- **AC/DC with the machine screen.** padglhost logs "machine screen: the game
  window is drawn through it".
- **The other titles.** See the ticket's final report.

## Multi-boot

The boot menu's colour adjust (PAD-307) is Spike 2 only:

- Spike 3 multi-cards boot through `padselect_s3.sh`, with no `own_color`.
- The S3 backend has no `settings_tile`.

The selector's `--apply-color` finds the tunable text by bytes, so it would also
work on a patched 64-bit program. No change needed.
