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

### JJP: done (The Godfather proven; every title the emulator boots)

- **Where the defaults live.** They are compiled into the encrypted game, so
  nothing in the ISO can be read or patched. What a boot does is plain:
  - every setting is `<JJPEDIR>/<GAMENAME>/vf/adj/<filename>`, one 8-byte
    little-endian number. A first boot writes each missing one with its
    compiled default (Godfather 02.03: 455 files).
  - every boot writes `vf/info/adj_info.json`: each setting's menu name,
    file name, menu page (`subhead`), value type (Int64, YesNo, OnOff,
    Currency in cents, OffInt64, Custom...), default, min, max and help line,
    by section (hidden, system, pricing, coil, game, high_score, audio,
    redemption, network_advanced). Each list ends with a null.
  - high scores are `vf/misc/high_scores<n>`: 288-byte records, the name
    NUL-padded in bytes 0-127, the score an int64 at 128. Record 0 is the
    Grand Champion. Each mode champion is one such record in
    `vf/misc/<mode>champ<n>`. The menu's `<mode>champcredit<n>` rows name them.
  - `vf/info/game_info.json` also holds the key's dongle id and serial: PAD
    reads only `software_version` from it and never keeps the rest.
- **The tab** (`plugins/jjp/settings.py`) reads a boot of the title on the
  emulator. It prefers the runtime's `pad_factory/` record, falling back to
  the jail's live `vf`. Settings come from `adj_info.json` (pricing,
  standard, game, high score, audio and redemption sections), and the names
  from the score files. The record is cached in app data (`jjp_factory/`),
  so the tab still works when Linux is stopped. A live `vf`'s scores only
  count the first time, because a played game's names aren't the stock ones.
  The tab is handed the install ISO (`READS_ISO`), since the ISO names the
  title and the project folder doesn't.
- **The bake** is `pad_defaults.seed` in the title's mode folder: a
  `game <GAMENAME>` line, then `<path under the game folder> <hex bytes>`
  for each changed setting and score file. The Modes tab writes it before a
  build, a try or a stick (`_jjp_seed_defaults`), and only when the selected
  card is that title. `mkjjpmodes.py` carries it (`SEED_FILE` in
  `folder_files`), and a folder holding only a seed passes `check_modes`.
  The JJP Write doesn't carry PAD's runtime, so the modes build is the way.
- **The runtime** (`jjpmodes.c`): `seed_defaults` runs at load, before the
  game reads `vf`. It writes each listed file only when the machine has none
  (`fopen "wbx"`) and refuses a seed for another GAMENAME. On the emulator
  only (`PAD_JJP_EMU=1` from `run_game.sh`), `factory_snapshot_start` keeps
  `pad_factory/`: this boot's `adj_info.json`, `info.json` (game and
  version) and the score files the game made itself this boot.
- **Partly seeded `vf` works.** The game keeps the seeded files and writes
  the other 450-odd itself.

### Spooky: Rick and Morty, Alice Cooper, Halloween, Ultraman and Looney Tunes done, the rest can't be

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
  Halloween's and Ultraman's games look for `code_H78.pkg` and `code_UM.pkg`
  (`staticVars.correctUpdateFileName`), and Write now says those.
- **Halloween and Ultraman high scores: done.** The defaults are
  `config/default_highscores.config` (six initials/score line pairs under
  `[CLASSIC]`). `highscoreHandler.load_scores` reads it when the machine has
  no `/game/highscores.config`, and `reset_scores` copies it over that file.
  The tab reads it from the `.pkg` by streaming gpg into the tar reader (it is
  the ninth entry, so 0.1 s), and the GPG build swaps the patched file in
  (`create_tar_gz(replace=...)`). Initials are 1 to 3 letters A to Z, like
  the game's name entry. Mode champions are compiled in.
- **Halloween and Ultraman settings: done.** The settings are not compiled
  constants after all. `machineSettings` is an unused leftover. The live
  settings are the `IOFeature` classes `Machine_Standard`,
  `Machine_Pricing`, `Machine_Replay` and `Game_Features`, each saved as
  `/game/_<class>.json`. `IOFeature.Load` reads the saved file. When there
  is none, it reads `/game/code/config/<same name>` from the update, deletes
  it, and saves. So the bake ships `config/_machine_*.json` in the shape
  `Save()` writes (every setting of the class, with `which` and `value`),
  and a fresh machine starts from it. A machine with saved settings keeps
  its own, and there is no factory reset of settings. The stock values exist
  only in each class's constructor (`new setting_options({min, max}, which,
  increments, "DISPLAY")`). `plugins/spooky/unity_settings.py` reads them
  with a small ECMA-335 metadata reader and a stack walk of the constructor
  IL: 43 rows on Halloween, 46 on Ultraman. Replay type is left out because
  its choices are enum names built at run time. The game program sits near
  the end of the 0.75 GB package (minutes to stream), so the tab reads the
  settings from the extracted project folder when one is set
  (`prefer_project`). From the package alone it shows the names only.
  Coil, servo and audit classes are left out.
- **Looney Tunes: done.** The game (Godot 4.1) ships plain GDScript source,
  `res://autoloads/settings.gd` and `data.gd`, in the same dict shape as
  Barrels of Fun, so `plugins/bof/gd_text.py` reads the source and the BoF
  module does the rest: 151 rows and 26 high-score and champion names. With
  no saved `user://user_settings.cfg` the game saves the literal `current`
  values; a factory reset copies `default`. Both are set. The tab reads the
  scripts straight out of `main.x86_64` inside the `.looney` tar (1.2 s) or
  from the project folder. Rebuilding the 1.7 GB pack is not needed: the
  update carries the patched copies in `pad_defaults/` beside the binary
  and an `override.cfg` whose `[autoload]` lines point `Settings` and `Data`
  at them (the same way the PadModes runtime loads). When modes are on the
  card too, both go into one `override.cfg`. Only scripts that changed are
  shipped.

The other families keep their defaults inside the game program:


| Family | Defaults | Route |
|---|---|---|
| Rick and Morty, Alice Cooper (P-ROC) | Same SkeletonGame YAML templates as AP | AP module reused |
| Halloween, Ultraman | `config/default_highscores.config` text; settings are `IOFeature` JSON seeded from `config/_machine_*.json` | Initials file + starting-settings JSON (done) |
| Beetlejuice, Scooby-Doo, Evil Dead, Texas Chainsaw | Compiled into the Unity DLL | IL patch, or a seeded live JSON |
| Looney Tunes (Godot) | GDScript source dict literals in the PCK, same shape as BoF | Patched scripts + `override.cfg` autoloads (done) |
| pinHeck | Compiled into the PRG; live data in EEPROM | Table offsets unknown |

### Barrels of Fun: done

- **Where the defaults live.** Dict literals in compiled GDScript (`.gdc`,
  Godot 4) inside the game binary's PCK: `table["key"] = {"type", "min_value",
  "max_value", "increments", "current", "default", "options", ...}` in
  `cooper/autoload_stems/settings_stem.gdc`, with the title's own
  `autoloads/settings.gdc` adding rows and `x.y.current = N` overrides. The
  default high scores (with `"inits"`) are in `autoloads/data.gdc`. With no
  saved `user_settings.cfg`, the game saves the literal `current` values.
- **Reading.** `plugins/bof/gdc_tokens.py` decodes the token stream (4.4 =
  version 100 with an unused fourth header word, 4.5 = version 101), the
  XOR-ed identifiers and the `encode_variant` constants.
  `plugins/bof/settings.py` maps each setting to a row (options -> enum,
  bool -> toggle, int range -> number, float -> enum of steps; NET rows are
  left out) and each `inits` dict to a high-score slot.
- **Baking.** A new constant is appended and the LITERAL token re-pointed, so
  the script's size and line maps don't change (a leading MINUS stores the
  negated value). Both `current` and `default` are set. The rebuilt scripts
  ride into the pack through `may_packer.pack_pck(extra=...)`, which needs
  the pack's file directory; an encrypted directory (Dune, Bon Jovi) is fine.
- **Encrypted entries (PAD-2356).** No game encrypts its settings or score
  scripts: Labyrinth 2026.01.30, Dune 2026.11.10, Winchester 2026.04.29 and
  Bon Jovi 2026.10.01 were read. Dune has no encrypted entry at all; Bon
  Jovi's 64 are tiny `.gd.uid` files. A build that does encrypt them is
  refused with a plain reason.
- **Bon Jovi** keeps the shared scripts under `BICS_cooper/`. The tab reads
  it, and says the app can't build its updates (a signed disk image).
- A `.fun` update shows a note to extract it and pick the project folder.

### Dutch Pinball (The Big Lebowski): done

- **Settings.** Every update zip carries `<version>/database/database_default.db`
  (SQLite). Its `setting` table holds each row's options ("1,10" a range
  stepped by `increments`, "1,0;yes,no" values then captions, "0,0.5,1" a
  list), `default` and `value`. `game/main.py` copies that file to
  `database.db` when the machine has none, and Factory Reset deletes
  `database.db` and restarts. The bake writes both `default` and `value`.
  Rows with no default (the coil times, which come from `machine.yaml`) are
  left out. Groups are the menu page each setting sits on (`menuitem`, by
  `order` and `level`).
- **A machine already running** keeps its own `database.db` through the
  update. `game/update.py` runs a fixed list of `update_<v>.sql` scripts, so
  a new script would never run.
- **Initials.** There are no stored high scores. The attract query
  (`game.modes.attract`) adds five made-up ones (THE, NAM, TDK, DUD, SMK;
  scores from "Default Highscores Level") with `UNION ALL`. That module is
  Python 2.7 bytecode in the PyInstaller `start`. Three letters for three
  letters keep the bytecode valid, so `plugins/dp/settings.py` repacks that
  one module at the end of the PYZ, rewrites the PYZ's marshal table and the
  CArchive table and cookie, and leaves the bootloader and every other module
  as they were.
- **Alice's Adventures in Wonderland.** It is a native program on its own
  disk image, with no settings file to change.

### CGC: not found

- **What runs.** The remakes run the Williams WPC ROM.
- **What was found.** The adjustment names are in the ROM.
- **What's missing.** The default table was not found, which would take 6809
  disassembly.
- **Cactus Canyon and Pulp Fiction.** Their defaults are unknown.
- **Live settings.** These are in FRAM.

### Williams WPC, Data East, Sega, Capcom and Stern SAM (ROM games): not found

- **What runs.** Each game is its CPU ROM, run in PinMAME (the `williams` and
  `pinmame_classic` plugins). Its settings live in battery RAM (PinMAME's `.nv`).
- **Why not.** The factory defaults are a table inside each title's ROM code,
  found the way CGC's would be: by disassembling that ROM (6809 for WPC and Data
  East, 68000 for Capcom, ARM for SAM). A patched ROM also needs its checksum
  fixed, or the game halts at boot. That is a separate job for each title, so
  none was done here.

### Pedretti: can't be done

There are no game files on hand and no emulator. Funhouse 2.0's config is encrypted.

## Rig results (2026-12-15)

- The Godfather 02.03 (JJP, 2026-12-16; the Godfather key borrowed over
  USB/IP, Ubuntu jail, hidden, muted, a fresh `vf` each boot). A boot with
  the runtime and no seed kept `pad_factory` (settings list, game and
  version, 20 stock score files). `read()` on the ISO gave 347 rows and 28
  names; `write_seed` with Free Play off, Balls Per Game 5, PAD as Grand
  Champion, DVB at High Score 1 and DAD as Honor Champ wrote 4 files' worth.
  The next fresh boot logged "defaults: 4 file(s) seeded, 0 kept". Its
  `vf/adj` read freeplay 0 and ballspergame 5, and the attract showed 5
  Balls / Game, INSERT PAYMENT, DVB on top, Grand Champion PAD and Honor
  Champ DAD. The game's own restart logged "0 seeded, 4 kept".

- Looney Tunes 2025.10.08 (2026-12-16; `.looney` built by the Write
  pipeline's `create_tar` with Free Play off, Balls per game 5, PAD as Grand
  Champ and DVB; slot 1, hidden, muted, a fresh Godot user folder each boot).
  Saved `user_settings.cfg`: balls 3 / free play true (stock), 5 / false
  (baked). Stock attract shows PRESS START, FREE PLAY and GRAND CHAMP BUGS;
  baked shows INSERT COIN, CREDITS: 0 and GRAND CHAMP PAD.

- Barrels of Fun, whole path (PAD-2356, 2026-12-24): Winchester 2026.04.29,
  Dune 2026.11.10 and Labyrinth 2026.01.30, each extracted and written to a
  new `.fun` by the app's own pipelines with Free Play off, Balls per game 5,
  PAD as Grand Champion and TST first; that `.fun` then unpacked and booted
  by the emulator (hidden, muted, fresh Godot user folder) beside the stock
  build. The changed builds ask for coins and list PAD and TST. For a stock
  run use the binary from the `.fun`: Extract relabels the project's copy
  (GBOF to GDPC), which the game won't load.

- Barrels of Fun, Winchester (2026-12-16; game binary rebuilt by the real
  `pack_pck` with Free Play off, Balls per game 5, PAD as Grand Champion and
  DVB first; slot 1, hidden, muted, a fresh Godot user folder each boot).
  The game's saved `user_settings.cfg` says free_play true / balls 3
  (stock) and false / 5 (baked). Stock attract shows PRESS START and GRAND
  CHAMPION SARAH; baked shows INSERT COIN, GRAND CHAMPION PAD and
  1 - DVB 4,000,000.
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
- Dutch Pinball, The Big Lebowski 1.15 (`TBL-v1.15.zip` extracted, then
  rebuilt by the Write pipeline as 1.16 with Free play No, Balls per game 5
  and PAD for THE; slot 1, hidden, muted). The proof builds are the 1.15
  build hard-linked without its leftover `database.db`, so each boot is a
  fresh machine. The game made its own `database.db`: stock has Balls per
  game 3 and Free play yes, baked has 5 and no. Stock attract shows no
  credits line, and Start began BALL 1 PLAYER 1. Baked shows CREDITS 0 on
  every page and Grand Champion PAD, and Start with no credit stays in
  attract. The repacked `start` boots like the stock one. The rig's base
  image build (`TBL_justin_113_v10`) is only a `.partial`, with whole
  assets but a cut-short 1.13, so the proof builds borrow its assets.
- Spooky, Halloween 1.18 (`code_H78.pkg` extracted, then rebuilt by the Write
  pipeline with PAD as Grand Champion and DVB as 2nd Place; slot 1, hidden,
  muted, `SPK_FRESH=1` so each boot has no saved scores). The game's live
  `/game/highscores.config` reads MAT / CON (stock) and PAD / DVB (baked).
  Attract shows GRAND CHAMPION PAD and 2ND PLACE DVB where stock shows
  2ND PLACE CON.
- Spooky, Halloween 1.18 settings (rebuilt with Free Play ON, Balls per game
  5, PAD and DVB; slot 1, hidden, muted, `SPK_FRESH=1`). After a fresh boot,
  the game's own saved `_machine_pricing.json` and `_machine_standard.json`
  say free_play OFF / balls 3 (stock) and ON / 5 (baked). The shipped
  `code/config/_machine_*.json` is gone afterwards, because the game
  consumed it. Stock attract shows INSERT COINS. Baked shows FREE PLAY with
  GRAND CHAMPION PAD.
