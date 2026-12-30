# Spooky Pinball multi-boot (PAD-980)

Several builds of one Spooky game on one machine, and a boot menu at power-up: the flippers
choose, START boots, the countdown boots the remembered choice. The menu is the same code
selector the Stern card, JJP, Barrels of Fun and Big Lebowski machines carry
(`tools/spike2_emu/codeselect`), built for these machines as `spkselect` (`make PLATFORM=spk`).
Asked for by daveyvandy: "for all supported Spooky games".

STATUS: done for every Spooky title that runs on a PC - the seven Linux ones and the two
P-ROC ones - built end to end (menu, button readers, launchers, builder, the Multi-boot tab)
and proven in the rig title by title (*Proofs*).

## Which games

| family | titles | multi-boot |
|---|---|---|
| Debian PC, Warden/Pinotaur board, the game is `/game/code/uptest/main.x86_64` | Beetlejuice, Scooby-Doo, Texas Chainsaw Massacre, Evil Dead, Looney Tunes, Halloween, Ultraman | this design |
| Arch PC, P-ROC, Python game | Rick and Morty, Alice Cooper's Nightmare Castle | a second design (*P-ROC titles*, below; *Work list* 7) |
| pinHeck System (PIC32 + Propeller, DMD) | America's Most Haunted, Rob Zombie, Domino's, Jetsons | **not possible** without new firmware (below) |
| Total Nuclear Annihilation | - | the app cannot open its updates at all |

## How the Linux titles start their game and take an update

Read off each title's update and Clonezilla restore image (decompiled Assembly-CSharp.dll,
Looney's GDScript, the boot files), 2026-11-03.

| | Beetlejuice, Scooby-Doo, Evil Dead | Texas Chainsaw | Looney Tunes | Halloween, Ultraman |
|---|---|---|---|---|
| OS, user | Debian 12, norville (sudo NOPASSWD) | Debian 12, root | Debian 11 root (eMMC) / 12 norville (SSD) | Arch "Pinix", root (home /game) |
| start | `~/.profile` -> `sway` -> `exec /game/code/uptest/main.x86_64` | `/root/.profile` -> `xinit i3` -> same | i3 or sway -> same | `/game/.profile` -> `startx` -> xinitrc `cd /game/code/uptest; ./main.x86_64` |
| update file | `*.beetlejuice` (GPG-SIGNED: a non-Spooky file installs in developer mode only), `*.scooby`, `*.ed` | `tcm-N_NN.pkg` | `*.looney` | any `code*.pkg` on a stick at attract (GPG symmetric, the app has the passphrases) |
| unpacked into | `/game/update` by the service menu; `.profile` copies it in at the next boot (backup to /game/backup) | same | same | `/game/test` (the INSTALLED build's `config/test`) moves `uptest`, `assets`, `config` into /game/code right away |
| archive layout | flat (root = uptest) for BJ/Scooby; ED: `uptest/` + `assets/` | `uptest/` `assets/` `config/` | flat | `uptest/` `assets/` `config/` |
| per-build absolute paths | BJ/Scooby: `/game/code/uptest/{lightshows,speaker_kit.hex,_profile,...}`; ED: `/game/code/assets` | `/game/code/assets`, `/game/code/config` | none (the pack is inside the program) | `/game/code/assets`, `/game/code/config` |
| shared settings, scores | BJ/Scooby `/game/code/config`; ED `/game/{settings,game_settings,audits}` | `/game/{settings,game_settings,audits}` | `/game/godot/app_userdata/GDToons` | `/game/*.config`, `/game/*.json` |
| /game free | 220-230 GB (BJ, ED) | **5.8 GB** (9.3 GB eMMC) | 12.5 GB eMMC / 216 GB SSD | 14.7 GB |

Every install checks only that `uptest/main.x86_64` (flat: `main.x86_64`) exists, and every
start script `chmod +x`es it. No title checks its own program, hashes its files or compares
versions. The login profiles (BJ, Scooby, ED, TCM, Looney) roll back to `/game/backup` at
boot when `uptest/.backup_file` is missing; the game touches it once it is up. Beetlejuice and
Scooby-Doo md5-compare `uptest/_profile`, `sway_config` (and Scooby's `i3_config`, BJ's udev
rule and `speech.py`) with the installed copies at every start and copy + reboot on a
difference. Unity finds `main_Data` beside the program it runs; Godot's pack is inside the
program. Every stock install deletes its own folder first (`rm -rf /game/code/uptest/*`,
ED `/game/code/assets/*`), and Halloween's helper MOVES the folders.

## The design

ONE update file of the title's own kind, under the primary's own name (the menus list by
extension, Texas Chainsaw by `tcm-N_NN.pkg`), installed with the machine's own update. Its
`uptest/main.x86_64` is the launcher (`codeselect/padselect_spk.sh`); everything else travels
in `uptest/pad/`:

| in `pad/` | what |
|---|---|
| `spkselect`, `spksw`, `font.ttf` | the menu (static, X11 - every cabinet's desktop runs X or Xwayland, since the games are X clients) and its buttons off the board's tty (`spksw.c`: Warden `>152 n` / Pinotaur `<0x58 0x83 n`, three switches every 20 ms, nothing configured) |
| `spk.conf` | `board=`, `L= R= S=` (Warden 86/80/87, Pinotaur 81/80/87), `root=<name> <path>` per per-build folder outside uptest |
| `images.conf`, `media/` | the menu |
| `b0/` | the primary build WHOLE, laid out as the machine has it: `uptest/...` (+ `assets/`, `config/`) |
| `d<k>/`, `d<k>.removed` | build k's files that differ from b0's, and the ones it lacks |
| `builds.txt` | `b<k> d<k>` |

At every power-up the launcher (tested by `codeselect/test/padselect_spk_test.sh`):

0. after an install, moves `uptest/pad` to `/game/pad` (the next stock install backs up and
   wipes all of uptest; builds there would be copied once more);
1. makes each build not made yet: `cp -al b0` + its files (+ deletions), hard links throughout;
2. puts every per-build folder (`/game/code/assets`, `config`) home into its build, renames
   (never symlinks: ED's install `rm -rf`s through one), recorded in `pad/roots` after each
   rename so a power cut is recovered;
3. touches `uptest/.backup_file` (a power-off at the first menu must not roll back);
4. shows the menu; kills the button reader before the game opens the board;
5. points `/game/pad/live` at the choice, makes every entry of uptest a symlink through it
   (lightshows, `_profile` ... - BJ/Scooby then find their own boot files unchanged), moves the
   build's `assets`/`config` folders into place, and runs `/game/pad/b<k>/uptest/main.x86_64`
   with uptest as its working directory.

**Two games on one machine (PAD-997).** Ultraman is Halloween's code base on the same Pinotaur
board, wired the same (`spktitles.py`), so the builder takes either beside the other
(`TITLES` `family`); every other title must still be one game. Both keep their settings,
audits and scores in `/game/*.config` and `/game/*.json` under the SAME names, each with its
own text in them (Ultraman's `BUMP BALTANS` is Halloween's `BUMP MIKES`), so a two-game
update's `spk.conf` names each build's game (`title=b<k> <key>`) and those files (`own=*.config
*.json`): before a build of the other game starts, the launcher moves them into
`pad/home_<old game>` and brings `pad/home_<new game>`'s back (`pad/home_owner` says whose sit
in /game; it changes only once every old file is kept, so a power cut is finished by the next
start). A game's first start gets `highscores.config` from its own build's
`config/default_highscores.config` (`seed=`): Halloween started without one writes one it then
dies on (`run_game.sh`). A one-game update writes none of these lines. A stock update installed
later starts with whichever game's files sit in /game.

Every failure ends on b0. A stock update later replaces `main.x86_64` and the menu is gone;
`/game/pad` stays (the owner can delete it from a stock install only by a restore image -
noted for the help).

| title | roots | board |
|---|---|---|
| Beetlejuice, Scooby-Doo, Looney Tunes | - | Warden |
| Evil Dead | `assets /game/code/assets` | Warden |
| Texas Chainsaw | `assets`, `config /game/code/config` | Warden |
| Halloween, Ultraman | `assets`, `config` | Pinotaur |

## P-ROC titles (Rick and Morty, Alice Cooper)

A different hook (*Work list* 7 has what was built).

* **Rick and Morty**: plugging in a stick with `rm-gamecode*.pkg` runs `codeupdate` as root
  (udev), which wipes `/game/RickAndMorty`, decrypts (AES, the app's key) and runs the
  package's `run-on-update.sh` as root: the hook can install a launcher as
  `~/.local/rmstart.sh` (rw /home, run by X in `/game/RickAndMorty`). A build only works AT
  `/game/RickAndMorty` (a font path baked into the bytecode): builds are switched by
  renaming folders. `/home` has ~3.5 GB free for a 3.5 GB build: builds must share files by
  hard links. Buttons: libpinproc (dpprocsw), SD14/SD8/SD15. The game runs as `launch`, no sudo.
* **Alice Cooper**: `ac-gamecode.pkg` (exact name), installed by `codeupdate` (root) into
  `/game/code` after wiping it. The game installs the package's `xinitrc` when the current one
  lacks the words `uptest` and `delete`; the launcher's xinitrc must contain both. Unity screen
  + Python game both hard-code `/game/code`: switched by renaming. 14 GB free. Buttons
  SD14/SD10/SD15 via libpinproc.

## pinHeck System games: not possible as a file

One SD card, read only by the Propeller A/V chip, which takes the first `*.PRG` and the first
`DMD`/`SFX` folders by fixed name and reflashes the PIC32 game CPU from it on UPDATE CODE
(30-60 s, settings reset to defaults, no version check). The PIC32 holds one game, and only
the game program reads the flippers, so there is nowhere a menu could run without a new
Propeller kernel and a patched game program per title and version; America's Most Haunted
cannot even update its game code from the card. Owners can keep one card per build.

## Work list

1. DONE `spksw.c` - proven against the rig's Warden (Beetlejuice) and Pinotaur (Halloween)
   boards: presses and releases of L, R and START.
2. DONE `make PLATFORM=spk` (spkselect + spksw, static, `test/check_elf_spk.sh`).
3. DONE `padselect_spk.sh` + `test/padselect_spk_test.sh` (9 cases).
4. DONE `mkspkmulti.py` (plan / build / verify / inspect / inject / media, the DP builder's
   command line; every packing; member lists kept so the tab's plans are instant) +
   `ensurespkselect.sh`; tests/test_mkspkmulti.py.
5. DONE `machine_sim.sh` (+ `spkmarkmod.py`, `run_game.sh` SPK_MACHINE=1): the multi-boot
   built from the stock update and a marked copy, installed into the slot's /game as the
   title's own install leaves it, two power-ups through the title's start command on the
   rig's board. PASS on all seven: see *Proofs*.
6. DONE The Multi-boot tab: `multiboot_backend.SPOOKY`, `multiboot=True` on the Spooky
   manufacturer, the words, the help, docs/guide/multi-boot.md, tests/test_multiboot_spk.py,
   scripts/shot_pad980.py.
7. P-ROC titles (Rick and Morty, Alice Cooper).
   a. DONE `codeselect/padselect_proc.sh` + `test/padselect_proc_test.sh` (7 cases; in
      `make PLATFORM=spk check`, which builds dpprocsw too; ensurespkselect.sh installs
      both). The stock build stays IN the folder (`/game/RickAndMorty`, `/game/code`);
      the others live in `<folder>/.pad` (both updaters' `rm -rf <folder>/*` skip it); a
      switch renames the folder's entries out (`.pad/<live>`) and the chosen one's in,
      carrying `keep=` files (`config/game_user_data.yaml`, `game_user_settings.yaml`),
      `.pad/swap` recovering a power cut either side. `PAD_MULTIBOOT_LIVE` in the folder
      ("b<k> <stamp>", a plain file the updaters' wipe takes) says it is ours; without it
      the folder's own game starts; a new stamp is a new multi-boot (old builds go).
   b. DONE `mkspkmulti.py` (+ `mkspkproc.py`, tests/test_mkspkproc.py) for `rm_pkg` / `ac_pkg` (AES zip: plugins/spooky/crypto.py): the
      zip's root = the stock build whole (it is what the updater unzips into the folder),
      `PAD_MULTIBOOT/` = the launcher (padselect_proc.sh), spkselect, dpprocsw, font,
      proc.conf, images.conf, builds.txt, d<k>/, d<k>.removed, media/ - NOT a dot folder:
      Alice Cooper's pkgprocess copies `extracted/*`, which skips dot entries - and
      `PAD_MULTIBOOT_LIVE` = "b0 <stamp>". The hook renames PAD_MULTIBOOT to .pad:
      * Rick and Morty: the zip's `run-on-update.sh` is ours (codeupdate runs it as root,
        then deletes it): run Spooky's own (shipped as PAD_MULTIBOOT/run-on-update.stock.sh)
        first, then `.pad` in place, then `~launch/.local/rmstart.sh` (back up the stock
        one once) = `[ -f /game/RickAndMorty/.pad/padselect.sh ] && exec bash ...; cd
        /game/RickAndMorty; exec python RMGame.pyc 2>> /tmp/runlog`. proc.conf: lib=
        /usr/local/lib, L=SD14 R=SD8 S=SD15, start=python RMGame.pyc 2>> /tmp/runlog.
      * Alice Cooper: its codeupdate runs no package script; its xinitrc (root) runs
        `./main.x86_64 . &` from uptest and then `python2 ACGame.py`. The zip's
        uptest/main.x86_64 is a one-time stub (the real player shipped as
        main.x86_64.real): put the real one back, PAD_MULTIBOOT -> .pad, install
        .pad/xinitrc (the stock one with the two start lines replaced by the launcher,
        falling back to them when it is gone; it keeps the words `uptest` and `delete`,
        so the game's self-heal leaves it) under unlock-root, then reboot. proc.conf:
        lib=/usr/lib, L=SD14 R=SD10 S=SD15, start = the two stock lines.
      SELECTOR_FILES gains dpprocsw + padselect_proc.sh (required for these two only);
      inspect/verify/inject read the zip; tests in tests/test_mkspkmulti.py.
   c. DONE `proc/machine_sim.sh` - PASS on both (*Proofs*). The proof: proc/run_game.sh SPP_MACHINE_GAME (the update installed into the slot's
      /game the updater's way, the hook run), netns.sh running `.pad/padselect.sh` with
      PADSELECT_START=: before it starts the game its own way; the reader is dpprocsw over
      the R&M package's payload/libpinproc.so.2.0 + tools/dp_emu/aaiw/aaiwshim.so
      (PADSELECT_PROCSW_PRELOAD, AAIW_PROC_CHIP=p3, presses on DPEMU_FIFO), libftdi1
      from a TBL cache folder, as tools/dp_emu/machine_sim.sh did.
   d. DONE The tab: TITLES gains both; the Spooky backend already took .pkg; fresh rows name
      them. The rig needed: Xvfb -noreset (the menu is its first client), the launcher flag
      held until the game's pid is written, the installed folder chowned as codeupdate does
      (protected_hardlinks), stand-in libftdi1 / libusb-0.1 for the reader's libpinproc.

## Proofs

`PAD_SLOT=<n> bash machine_sim.sh <stock update>` as root in PAD-Runtime, one title at a time:

| title | result |
|---|---|
| Scooby-Doo v2025.12.01.09 | PASS |
| Evil Dead 2026.07.15 | PASS (/game/code/assets = b1's own folder, moved in) |
| Texas Chainsaw Massacre tcm-1_00 | PASS |
| Looney Tunes 2025.10.08 | PASS |
| Halloween code_H78.pkg v1.18.1 | PASS (Pinotaur board) |
| Beetlejuice v2026.09.15.11 | PASS |
| Ultraman code_UM.pkg v1.18 | PASS (Pinotaur board) |
| Rick and Morty rm-gamecode-20220902.pkg | PASS (proc/machine_sim.sh; P3-ROC reader over aaiwshim) |
| Alice Cooper ac-gamecode.pkg 1.1.0.5 | PASS (proc/machine_sim.sh; the stub's xinitrc + reboot) |

Each: the menu on the game's screen, RIGHT + START on the rig's board picked the marked
build, the game in attract from /game/pad/b1, the next power-up's countdown booted it again
without making it again (2026-11-03/04, slot 1).

Two games (PAD-997, 2026-11-04, slot 1): `MSIM_EXTRA=code_H78.pkg machine_sim.sh code_UM.pkg`
- PASS. Ultraman v1.18 stock + Halloween v1.18.1 in one code_UM.pkg; RIGHT + START booted
Halloween's own code on the Ultraman board to its attract (Compass International Pictures),
Ultraman's seven /game files kept in pad/home_ultraman and Halloween's scores seeded from its
build; the countdown booted it again; LEFT + START booted Ultraman with its own files back
and Halloween's kept.

## The network at the menu (PAD-2500)

On, wired. The base images of Looney Tunes and Beetlejuice (2026.04.10) start `networking.service`, whose
`/etc/network/interfaces` has `allow-hotplug enp1s0` with DHCP; Beetlejuice has NetworkManager too. Rick and Morty has
no network of its own, menu or not; PAD's remote access gives it DHCP at start-up. The others' images were not read.

## Changing a finished multi-boot (PAD-2524)

`mkspkmulti.py update` takes `build`'s flags. The tarball is one gzip member per piece, each with its
content name and size in an extra field (`PD`), so an unchanged piece is copied without unpacking
it. Python's `tarfile` in `r|gz` mode stops at such a header: read it with `r:gz`, or a `GzipFile`
and `r|`. `inject` and `update` share the code. A changed game needs the first game's own file, and
a changed first game needs every game's.

## Giving the games back (PAD-2699)

`mkspkmulti.py extract --update MULTI --out-dir DIR [--image N ...] [--media-out DIR]` writes each game back out as an update,
checked against the id the build noted for it. A file is never renamed or written over (a clash goes into `Game N`),
and a game that does not check out is refused with nothing left behind. Beetlejuice is signed again, with PAD's key.
