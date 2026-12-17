# PAD-2157: remote access, Send, logs and backups on Barrels of Fun

Remote access (PAD's key-only server on the machine), finding the machine, Send to machine of an update's changed
files, status, logs, a replay's reading of them, backup and restore of the settings, audits and high scores, and a
restart, on Barrels of Fun's Labyrinth and Dune. Proven on 2026-12-16 with the vendor's real updates
(`lab.fun` Labyrinth 2026.01.30, `dune.fun` Dune 2026.11.10) installed by the **vendor's own updater** and run by
the **vendor's own login profile**, with the app's own code on the client side: 15 of 15 checks pass on each game.
Scripts and logs: `2026-12-16-pad-2157-bof-remote-access/`.

## What a Barrels of Fun machine gets

Labyrinth and Dune run on an x86-64 PC with Arch Linux (systemd). tty1 logs in as `pinball` by itself, and that
login's `~/.bash_profile` is the game's loop; `pinball` may run anything with `sudo` and no password. The root is
read-only while the game runs (the game makes it writable only to save settings). The game's update, a `.fun` on a
USB stick (gpg, then a tar), is how remote access goes on: nothing is reinstalled, no settings or scores touched.

- **How each game takes a new profile**: Labyrinth's updater `updatecode.sh` runs the update's
  `update/update.sh`, which copies `update/.bash_profile` over `~/.bash_profile`. Dune's updater (`updatecode.py`,
  pygame) only copies the program into `~/craze`; the Godot game itself copies the update's
  `updated_bash_profile` / `updated_updatecode` over `~/.bash_profile` / `~/updatecode.py` when the date on their
  line 2 is newer. The Write tab moves that date on with every build (`.bof_modversion`), so on and off builds
  from one project each win in turn.
- **Payload** (`core/ssh_bof.py`, `plugins/bof/remote_access.py`): a `padssh/` folder beside the game program
  (it lands in `~/extracted/decrypt/padssh`): the x86-64 Dropbear 2025.88 and SFTP server JJP uses (password logins
  compiled out), the shared start script, the trusted keys, and `pad-boot`. The profile changes in two places: at
  the top it runs `pad-boot` as root; `./startgame` becomes `pad_startgame`, which waits while `/run/pad-hold` is
  there. `pad-boot` makes the root writable, puts the server in `/usr/local` and the keys in `/root/.ssh`, masks the
  machine's own `sshd` for this start-up only (`systemctl mask --runtime`), starts PAD's (host keys made on the
  machine in `/var/lib/pad/dropbear`), and makes the root read-only again.
- **Off**: an update built with remote access off carries `pad-boot`'s off form: it stops PAD's server, removes its
  files, unmasks the machine's own `sshd` (and starts it if it was enabled), and removes itself. A project that
  never set remote access builds an update with none of this, its profile untouched.
- **Send, care, scan** (`core/maker_machines.py`): a Barrels of Fun machine is told by `/home/pinball/craze`; its
  game's name is read from the updater (the `.fun` it takes); its programs are `GDCraze.x86_64` / `game.x86_64`.
  A Send holds the profile's loop, ends the game, writes the changed files with the root made writable around the
  writes (owner taken from the folder), and takes the hold away: the game starts again on the new program, with
  no reboot. Machine care's logs (the game's `app_userdata/<game>/logs`, the updater's `log.txt`, the journal, a
  report), settings backup and restore (`app_userdata/`, refilled with the game held, the old contents kept as
  `/var/lib/pad/app_userdata.pad-old.tar`), and restart, all the same way.
- **Cannot take it, and why** (`core/maker_machines.py` `CANNOT`, shown on the Network tab and in the Write log):
  **Winchester Mystery House**: its updates carry only the game program, its board firmware and an md5; its updater
  only copies the program, so nothing an update brings runs outside the game. **Bon Jovi**: its update is a systemd
  disk image signed by Barrels of Fun and checked against their key, so PAD can't build one the machine takes.

## Bugs the proof found, fixed

- The scan named every machine that was neither Stern nor JJP "unknown": the Pinball Brothers branch of the game
  line always answered (its default `G=/game/unknown`). Each maker's branch now answers only on its own machine
  (`core/remote_send.py` `GAME_LINK`; `test_scan_names_the_game` runs it on a Barrels of Fun, Pinball Brothers and
  plain root).
- Restore refused PAD's own Barrels of Fun backups: it only accepted the `nv`, `perm`, `nvram` roots. It now accepts
  each maker's backup root (`core/machine_care.py` `read_backup`).
- A headless Write (no app window) could decrypt in one WSL distro and pack in another while the runtime's status
  was not yet read; `build.py` reads it first. The app reads it at start, so the app was never hit.

## The proof

1. **Build** (`build.py lab|dune on|off`, `build-*.log`): the app's own Barrels of Fun Write of the vendor's `.fun`,
   remote access on for a throwaway client key; then off. Dune's on build is 2025.06.24 and its off build 2025.06.25
   (stock 2025.06.23). The on updates leave a Send record (13 files on Dune); the off updates none.
2. **Stand-in machine** (`prove.sh lab|dune`, root in WSL Ubuntu): an overlay over that Linux's root (its upper
   layer on an ext4 image of its own), in its own mount, UTS and network namespaces (192.168.78.50; the client at
   .1 in another; nothing on the host's network). User `pinball` with password-free sudo. Each power-up: every
   process killed, `/proc`, `/tmp`, `/run`, `/dev` new, root writable, then a tty1 stand-in logs `pinball` in with
   `bash --login` (and again when that login ends), so the **vendor's profile runs unmodified**. Stood in: `reboot`,
   `systemerror`, `nocode`, `logs`, `fbset`, `parsesettings`, `usleep`, `systemctl` (logged, never run), the game
   (`~/startgame` logs the program it would start and runs a stand-in named like it, which makes the root read-only
   as the game does; on Dune it also does the game's date check and copy of the profile and updater) and
   Labyrinth's progress screen. Dune's updater is the vendor's own pygame script, run with SDL's dummy display
   (pygame put in the stand-in only, its five screens stood in by plain pictures); the stick counts as pulled once
   the program validates. The stick is the build's folder, mounted read-only (so Dune's updater can't leave its
   `logs.txt` on it).

| Power-up | Labyrinth | Dune |
|---|---|---|
| 1 factory, then the on update | no port 22; the vendor's updater installs it (state 6) and the new profile | no port 22; the vendor's updater installs it: md5 validated, reboot |
| 2a | | the game installs the new profile (line 2 2025.06.24); no port 22 yet |
| 2 | `dropbear_2025.88`; `pad-boot` masked and stopped `sshd`; root read-only | the same |
| client | 15/15 (below) | 15/15 (below) |
| 3 | `dropbear_2025.88` again | the same |
| 4 the off update | no port 22; PAD's files gone; `sshd` unmasked; the game runs | no port 22 from power-up 4a on (`pad-boot`'s off form ran); PAD's files gone; `sshd` unmasked; the game installs the off profile (2025.06.25); the game runs |
| 5 | as 4 | as 4 |

3. **Client** (`client.py`, `GAME=lab|dune`, in `lab/client.log`, `dune/client.log`): WSL Python with the app's code and its own
   throwaway key. Setup changes 20 bytes of the machine's program (a different build of the game, size kept).

| Check | Labyrinth | Dune |
|---|---|---|
| found on the network (the app's scan, no address given) | `dropbear_2025.88`, lets in, game lab | the same, game dune |
| status | game lab, system, uptime, disk room, "Remote access" from PAD | game dune, the same |
| Send as a delta | "Sent 1 changed file (4.0 GB) to the machine; the game restarted on them." in 91 s | "Sent 1 changed file (2.7 GB) …" in 51 s |
| game restarted on it | new program file, started by the profile's loop | the same |
| no reboot, no hold left | no reboot logged, `/run/pad-hold` gone | the same |
| root read-only again | `ro` | `ro` |
| original kept | ledger "saved", `/var/lib/pad/send/orig/...` is the old program | the same |
| owner kept | `pinball 755` | the same |
| second Send | "The machine already has this build: nothing to send." | the same |
| logs | report, the game's log, journal, settings | the same, plus the updater's `log.txt` |
| a replay reads them | maker bof; no games, and why | the same |
| settings backed up | `app_userdata/GDCraze/` audits, settings, log | `app_userdata/GDHarvest/` |
| settings restored | after a change and a stray file: every file as backed up, old ones in the tar | the same |
| game back, root read-only, no reboot | yes | yes |
| restart the game (Machine care) | `PAD_SEND_RESTARTED`, a new game start | the same |

Not stood in: the game itself (it needs the cabinet's boards), and the machine's own `sshd` (the stand-in's
`systemctl` logs what `pad-boot` asks of it). Arch's own login and `sudo` are Ubuntu's here; the profile and
updaters use only `bash`, `sudo`, `gpg`, `tar`, `cp`, `pkill`, and Python 3 with pygame on Dune.
