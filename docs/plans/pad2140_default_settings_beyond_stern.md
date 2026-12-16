# PAD-2140: the Default Settings tab beyond Stern

The Defaults tab used to cover only Stern Spike 1/2/3, where it patched the game ELF.
This plan brings it to the other makers. For each one it records where the factory
defaults live, how a build can carry changed ones, and the rig proof. A maker that is
not done says why.

## Shape

- `core/default_settings.py` maps a manufacturer key to a settings module:
  - `read(path) -> Defaults(rows, slots, where)` gives the tab's rows (the Stern row
    shape) and its high-score slots.
  - `bake(source, values, names, log) -> (n, {relative path: bytes})` gives the
    files a build carries in place of the project's own.
- The Defaults tab (`webui/tabs/defaults.py`) loads a non-Stern game file through
  `read_image(path, mfr_key)`. That returns `("ok_generic", Defaults, path)`, which
  fills the form and the High Scores block. The page then uses maker-neutral words
  (`words(s)` in `defaults.js`).
- The app hands the merged active preset plus staged edits to the Write pipeline as
  `pipeline.default_settings` before the run starts (`App._hand_default_settings`).
  Each maker's pipeline bakes them into its own output. The Stern post-build hooks
  return early for other makers.

## Per maker

### American Pinball: done

- **Where the defaults live.** Two plain YAML templates sit inside the AES
  `.pkg` ZIP: `config/game_default_settings.yaml` and `config/game_default_data.yaml`.
  - The settings file is grouped as Group → Entry → options, increments, default.
  - The data file holds `ClassicHighScores` and the `*Champ` lists.
  - BBQ and Tank carry a second, byte-identical copy under `<game>/config/`. Every
    copy is patched.
- **How the game uses them.** It loads the templates, then
  `local_config/game_user_settings.yaml` over them. A fresh machine, or one after a
  factory reset, therefore takes the template defaults.
- **Reading.** `CbcReader` reads the encrypted package with random access, so opening
  a 1.5 GB `.pkg` takes about 0.2 s. A line parser is used because the app ships no
  PyYAML. It was checked against PyYAML on six titles: no entry wrong or missing.
- **Writing.** Only the `default:` line and the `inits:` field change, and comments
  and line ends are kept. `create_zip(replace=...)` puts the new bytes into the
  package, and the project folder is never touched.
- **Rig proof.** See the A/B in the ticket record.

### Pinball Brothers (Queen, Alien): done

- **Where the defaults live.** FreeWPC adjustment tables are compiled into `pinprog`
  as 32-byte records `{name, values → {min, max, step, render}, factory default,
  nvram}`. High-score initials are `default_high_score_initials[5][3]`.
- **Fresh NVRAM.** The game checks its NVRAM slots by checksum and falls back to these
  defaults when a check fails.
- **How a build carries them.** The bake patches pinprog through the text-patch
  route, so the ISO and `.upd` builds carry it.

### JJP: needs a runtime hook

- **Where the defaults live.** They are compiled into the encrypted game as
  `Adjustment` constructors (adj_list_*). Initials come from
  `ClassicHSTD::fill_in_defaults`.
- **Live settings.** These are `/jjpe/perm/vf/adj/<name>` files, 8 bytes each.
- **Why it isn't a file patch.** The game is encrypted, so nothing can be patched
  in a file.
- **The route.** The PAD runtime (`tools/jjp_emu/jjpmodes.c`) already hooks
  adjustments for Custom Code rows. It can override the stock defaults at
  construction, but the stock names must first be read from live memory.

### Spooky: Rick and Morty and Alice Cooper done, the rest can't be

- **Where the defaults live.** Rick and Morty and Alice Cooper's Nightmare
  Castle run SkeletonGame, so their defaults are the same two YAML templates
  as American Pinball's, inside a `.pkg` ZIP with Spooky's own AES keys.
  `plugins/spooky/settings.py` reads and bakes them through the AP module.
- **High scores.** Besides `ClassicHighScores`, the tab lists each game's
  named record tables: Rick and Morty's `...HSD` (22), Alice Cooper's
  `...HighScoreData`, `...TimeData` and co-op `...ScoreData` (25). Rick and
  Morty's several hundred `..._CHALLENGE` records are left out.
- **How a build carries them.** The Write pipeline puts the patched templates
  into the ZIP in place of the project's (`create_zip(replace=...)`).
- **Total Nuclear Annihilation.** Its `.pkg` key is not known, so it can't
  be read.
- **Install hint.** Alice Cooper's `codeupdate` takes `ac-gamecode.pkg`
  only. Write used to tell every `.pkg` to use Rick and Morty's name.

The other families keep their defaults inside the game program:


| Family | Defaults | Route |
|---|---|---|
| Rick and Morty, Alice Cooper (P-ROC) | Same SkeletonGame YAML templates as AP | AP module reused |
| Halloween, Ultraman | Compiled (Unity); `config/default_highscores.config` is text | Initials file; settings need a DLL patch |
| Beetlejuice, Scooby-Doo, Evil Dead, Texas Chainsaw | Compiled into the Unity DLL | IL patch, or a seeded live JSON |
| Looney Tunes (Godot) | GDScript literals in the PCK | Set at boot from the PadModes autoload |
| pinHeck | Compiled into the PRG; live data in EEPROM | Table offsets unknown |

### Barrels of Fun: needs .gdc token edits

- **Where the defaults live.** They are dict literals in compiled GDScript inside the
  PCK: `settings_stem.gdc` and `data.gdc`.
- **What's easy and what isn't.** The high-score strings are easy to patch, but
  numbers need edits to the bytecode tokens.
- **What's blocked.** `.gdc` substitution is disabled in may_packer, and Dune's PCK
  directory is encrypted.

### Dutch Pinball (TBL): settings possible, initials not

- **Settings.** They are in the SQLite `database/database_default.db`, table
  `setting`, columns default and options. This can be patched directly.
- **Initials.** They are Python bytecode inside the PyInstaller `start`, so they
  can't be changed.
- **AAIW.** Its storage is unknown (an overlay, `/opt/eeprom`).

### CGC: not found

- **What runs.** The remakes run the Williams WPC ROM.
- **What was found.** The adjustment names are in the ROM.
- **What's missing.** The default table was not found, which would take 6809
  disassembly.
- **Cactus Canyon and Pulp Fiction.** Their defaults are unknown.
- **Live settings.** These are in FRAM.

### Pedretti: can't be done

There are no game files on hand and no emulator. Funhouse 2.0's config is encrypted.

## Next (in this order)

1. Dutch Pinball TBL: patch `setting.default` in `database/database_default.db`
   on Write. The tab says the high-score names can't be changed. Rig proof
   on the dp emulator.
2. Spooky Halloween and Ultraman: high-score names only, from
   `config/default_highscores.config`. The tab says the settings can't be.
3. JJP: override stock adjustment defaults from the PAD runtime
   (`tools/jjp_emu/jjpmodes.c`), after reading the stock names live.

## Rig results (2026-12-15)

- American Pinball, Houdini 21.10.25: the first baked run changed only the
  initials. Houdini and Legends of Valhalla also ship
  `config/game_user_settings.yaml` (flow style), and a fresh machine takes its
  values over the template. The bake now patches that file as well, and the tab
  shows its values as the defaults. After a fresh boot with local_config wiped
  (slot 1, hidden, muted), the game's live `game_user_settings.yaml` says
  `Free Play: 'On'` and `Balls Per Game: 5`, and attract shows
  GRAND CHAMPION PAD.
- Spooky, Alice Cooper 1.1.0.5 (`ac-gamecode.pkg` extracted, then rebuilt
  by the Write pipeline with Free Play No, Balls Per Game 5 and PAD as Grand
  Champion; slot 1, hidden, muted). The rig starts each run from a fresh
  copy of the game. The game's own live `game_user_settings.yaml` says
  `Free Play: 'No'` and `Balls Per Game: 5`, and its `game_user_data.yaml`
  puts PAD first in ClassicHighScores. Attract shows CREDITS 0 instead of
  free play, and Start with no credit leaves all four balls in the trough.
- Pinball Brothers, Queen 2.1G (restore ISO plus a pbq0210G.upd rebuilt by the
  Write pipeline, with FREE PLAY No, BALLS/GAME 5 and PAD as the first name).
  The restore image ships a 2020 `queen.nvr`, and the rig's PBIO_FRESH copies
  it in. So the proof boots with an empty NVRAM folder instead, which is a
  factory-blank machine. Stock shows FREE PLAY / PRESS START with F M on top.
  Baked shows 0 CREDITS / INSERT COINS with PAD on top, and Adjustments ->
  System -> Adjustment 2 reads BALLS/GAME 5 (FACTORY DEFAULT). On this
  cabinet, Up steps forward in the menus.
