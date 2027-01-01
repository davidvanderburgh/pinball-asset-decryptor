# Pinball 2000 emulator rig (PAD-2571)

Runs Revenge From Mars or Star Wars Episode I from the dumps of a machine's chips, in the app's Linux. The Emulate tab
drives it (`webui/tabs/emulate_pinball2000.py`).

    wsl -d PAD-Runtime -u root -- env PAD_SLOT=7 PAD_HIDDEN=1 bash tools/p2k_emu/watch.sh /mnt/c/.../chips.zip
    ... bash tools/p2k_emu/status.sh | stop.sh | cancel.sh | cache.sh --list | shot.sh

## What runs

The machine is a PC with a MediaGX board, a sound board and a driver board. The emulator is
[Encore](https://github.com/ThomazPom/Encore-Pinball2000), a QEMU with those boards added. **It has no licence, so PAD
never carries a copy**: `encore.py` downloads the one release named there from its maker's page on the first start and
checks its SHA-256. `P2K_ENCORE_FILE` names a local copy instead.

| File | What it does |
|---|---|
| `watch.sh` | The tab's Start: download, lay out the chips, start, wait for attract mode. Its exit codes are at its top. |
| `encore.py`, `chipset.py`, `prepare.sh` | The download; the chips under the emulator's names; the cache of laid-out chips |
| `run_game.sh` | One game: its own mount and network namespace, no network |
| `playlog.py` | The app's Sound and video log: reads the words the game sends its sound board out of the emulator's memory and lists each recording (`PAD_PLAYLOG=1`) |
| `ballminder.py` | The balls: trough, lane, launch and drain, through the emulated switches. Writes the keyboard map, `switches.json` and `balls.json`, and answers `ctl.sh` (the controller, `tools/ap_emu/padstream.py`) |
| `keys.json` | The keys, switch numbers, balls and coil names of both games. The tab's Keys card reads it too. |
| `noslirp.c` | A stand-in for libslirp (`prebuilt/libslirp.so.0`), which the emulator wants loaded and never needs. Build: the line at its top. |

Settings, high scores and the update flash are kept per slot in `/var/tmp/pad_p2k/nv<slot>/<game>`. `P2K_FRESH=1` starts
without them. A game update among the chips is installed on top of them (the `update=` of `-M pinball2000`), and has a
memory of its own, `<game>-<version>`: the emulator keeps an installed update in there.

## Traps

- No sound at all: `status.sh` says `flash=0` when the chips came without the sound flash (28F800), which holds the sound
  board's program. `speakers=dropped` means the relay can't reach the PC's speakers. Attract mode is silent anyway.
- A program that connects to the game's console (`uart`) and doesn't read it freezes the whole emulator.
- Star Wars Episode I ignores Start while it says TESTING, so Ready comes a few seconds after attract mode begins.
- The emulator saves the settings when it is ended with SIGTERM, not with SIGKILL.

## The game runs, but there is no window

`visible=1` from `status.sh` only says that the window is open inside Linux. Windows shows it through WSLg, and that link
can be down while the game plays on. The tab looks at the Windows desktop itself (`webui/wslg_windows.py`). With nothing
else running in the app's Linux it restarts that and the game, once; after that it shows a warning with **Restart WSL…**.
