# Spike 1 emulation rig

Runs the **real** Stern Spike 1 game firmware (2015-2016 DMD generation:
WrestleMania, KISS, Whoa Nellie, Game of Thrones, Spider-Man VE, Ghostbusters)
on a PC under qemu-user — the Spike 1 analog of [`tools/spike2_emu/`](../spike2_emu).

**Read [`docs/architecture/spike1_emulation.md`](../../docs/architecture/spike1_emulation.md)
first** — it has the architecture, the boot trace, the device inventory, and
the privilege wall. This README is the operational quick-start.

## Status

**The game plays** (shipped in v0.174.0, 2026-08-31). With the device model
(patched qemu-user + the `s1hwshim` CUSE daemon) Game of Thrones LE,
Ghostbusters LE and WWE boot to attract, take coins, start a game, serve a
ball and score. `start.sh` is the everyday entry point: it boots the game,
installs the title's switch map, and starts the `s1ball.py` ball keeper
(`S1_BALL=0` turns it off). The app's Spike 1 Emulate tab drives the same
scripts, with the switch window's play keys, coin door and service buttons.
Sound is off unless `PAD_AUDIO=1`; it plays through Spike 2's audio chain on
its own port. The Default Settings tab reads and writes Spike 1 adjustments.
`s1savestate.sh` / `s1restorestate.sh` save and restore a running game
(root, criu, a guest booted with `S1_PIVOT=1`).

The board-EEPROM wall described in
[`docs/architecture/spike1_emulation.md`](../../docs/architecture/spike1_emulation.md)
is behind us; that file still has the architecture and the boot trace.

There are two run paths:

* **`launch.sh` / `run.sh`** — unprivileged (user namespace), `/dev/null`
  device stand-ins. Boots to the EEPROM wall. No root, nothing to build.
* **`emu_root.sh` / `run_root.sh`** — the device-model path (root, via
  `wsl -u root`): patched qemu + CUSE devices, boots past the EEPROM.

## Prerequisites (WSL2 / Linux)

- `qemu-user-static` (armel — `qemu-arm-static`, handles the soft-float binary)
- `binfmt_misc` with qemu registered **with the `F` flag** (Debian/Ubuntu's
  `qemu-user-static` package does this; check `cat /proc/sys/fs/binfmt_misc/qemu-arm`)
- python3 (uses the repo's pure-Python ext4 reader — no extra deps)

## Boot the game

```bash
# 1. Build the rootfs + game dir from a card image (run in WSL/Linux):
python3 build_rootfs.py /path/to/GOT_LE-1_37.iso ~/s1emu/rootfs ~/s1emu/game

# 2. Boot it (bounded; S1_STRACE=1 for a guest syscall trace):
export S1_ROOT=~/s1emu/rootfs S1_GAME=~/s1emu/game S1_STRACE=1
bash run.sh 10          # -> emu.log

# strace shows the boot reaching /dev/i2c-0 (the EEPROM wall).
```

`launch.sh` is the namespace launcher (`run.sh` wraps it with a bounded
process-group kill). Neither needs root.

### Device-model boot (past the EEPROM)

Needs root (via `wsl -u root`, passwordless on WSL) for CUSE + binfmt.

```bash
# NORMALLY YOU BUILD NEITHER OF THESE.  The app installs the binaries we build
# and pin in CI (pinball_decryptor/core/payloads.py + .github/workflows/
# payloads.yml): a static qemu-arm and a static s1hwshim, verified against a
# SHA-256 the app carries, dropped exactly where the two commands below would
# have put them.  `prereqcheck.sh` says which of the two are installed, where
# each came from (our build or this machine's), and what is missing.
#
# The from-source path below is for working ON the rig.
# one-time: build the patched qemu-user (generic ioctl passthrough) and the
# CUSE hardware-shim daemon.  Build deps are NOT listed here: prereqs.sh probes
# for them and names the ones THIS machine lacks, in apt's or pacman's spelling
# (`. prereqs.sh; s1_prereq_report qemu shim`).  start.sh asks it before either
# build, so a first Start names all of them at once instead of one per attempt.
# On Debian/Ubuntu the usual answer is:
#   apt-get install -y ninja-build libglib2.0-dev pkg-config flex bison gcc \
#                      libfuse3-dev python3-venv wget xz-utils
# python3-venv is the one that is easy to miss and stops the build dead: qemu's
# configure installs its own meson into a private venv, so meson is NOT needed
# and the venv is.
bash build_qemu.sh                                   # -> ~/qemubuild/qemu-arm
gcc -O2 -o s1hwshim s1hwshim.c $(pkg-config --cflags --libs fuse3)

# boot with the device model (as root, under `wsl -u root`):
export S1_ROOT=~/s1emu/rootfs S1_GAME=~/s1emu/game \
       S1_QEMU=~/qemubuild/qemu-arm S1_HWSHIM=$PWD/s1hwshim S1_STRACE=1 \
       S1_RUNS=3 S1_EE_FILE=/data/board_eeprom.bin S1_I2C_LOG=1
bash run_root.sh 20          # -> emu.log ; restores the stock binfmt on exit
```

Env: `S1_RUNS` = game_monitor-style restart count; `S1_EE_FILE` = persistent
board-EEPROM path (inside the chroot); `S1_I2C_LOG=1` traces every i2c
transaction (slave / R|W / len / bytes) to identify the board chips.

`emu_root.sh` registers the patched qemu in binfmt, starts the CUSE daemons,
binds them onto the device paths in a namespace, and runs the game as root
(which also makes `SCHED_RR` succeed). `run_root.sh` bounds it and **restores
the stock qemu-arm binfmt** afterward, so the Spike 2 rig is unaffected.

## The early cards (the 2012 home models)

`transformers_pin-1.0.18.iso` and its kin are Spike 1 too — the earliest
firmware era, with two 8-digit alphanumeric displays.  They extract and boot
like any other card; the rig picks the era from the markers `build_rootfs.py`
leaves beside the game and switches its responder (`s1early.py`), its display
decoder (`s1alpha.py`) and its boot patch (`s1patch.py`) accordingly.
`S1_NO_BINFMT=1` boots through the patched qemu explicitly without touching
the kernel's ARM handler.  The full read of the era is in
`docs/architecture/spike1_emulation.md`.

## The title's switch map

Clicks, play keys and the ball keeper all resolve through
`$S1_WORK/s1switches.json`. `start.sh` installs the curated
`switchmaps/<TITLE>.json` when there is one for the title; otherwise it starts
the **live registry walk** with the game:

```bash
# what start.sh runs itself; also usable by hand on a running rig
python3 s1swmap.py --work ~/s1emu --out ~/s1emu/s1switches.json --wait 600
```

The walk needs the game booted far enough to have registered its switches, so
the map appears a minute or two in; the switch window and the keeper both pick
it up while they run. The walk also writes `_trough_coils`, the coil the game's
own tables call the trough's, which the keeper puts a ball in the lane on. Some
games' tables name the wrong coil (Whoa Nellie, Can Crusher, Primus), so the
keeper also learns it: after START, with every ball home and the lane empty,
the coil the game fires over and over is the trough's.

The curated map is picked by the title folder on the card (`.game_name` in the
extraction), not by the image's file name, so `GOT_LE-1_37-modified.iso` gets
Game of Thrones LE's. To promote a walked map, drop it in `switchmaps/` as
`<that folder>.json` and check its trough coil (press START and watch the
retrying `0x40` coil frames in `ttyS4.cap`).

The static decode (`s1elf.py --switches`) names switches correctly but places
them wrongly, so it is not used for this file — see
`docs/architecture/spike1_emulation.md`.

## Switch-matrix / LED viewer

```bash
# Live view over a rig run dir (reads s1hw.state, writes s1sw.input):
python s1view.py --run-dir ~/s1emu/run

# Or a synthetic demo feed (works without a booting game):
python s1view.py --demo

# Or render one frame to a PNG:
python s1view.py --demo --png frame.png
```

The viewer shows the **switch matrix**, the **lamps / RGB LEDs** at their live
colours, and the **coils**; click a switch cell to inject a press. It consumes
the format-agnostic hardware-state model in
`pinball_decryptor/plugins/stern/spike1_emulate.py` (`HardwareState` /
`StateBlock` / `SwitchInput`), which the rig's node-bus decoder fills on a
live run.

## The saved boot (PAD-2502)

`s1warm.py` keeps one state per title after a boot
(`$S1_WORK/saves/.boot/<title>`) and starts the next run from it when
`core/warm_start.py` allows. What a boot is made of is in
`plugins/stern/warm_start1.py`. `PAD_WARM=1` turns it on; the app does. The game
loop waits (`$S1_WORK/holdoff`) while the state goes in, and boots when it does
not. Needs `S1_PIVOT=1` and criu, like the save slots.

A running game reads its pictures, the picture table and the sound samples from
`image.bin` each time, so a card with 10,005 moved pictures starts from the
stock card's saved boot and shows them.
