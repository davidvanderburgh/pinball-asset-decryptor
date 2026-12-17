# PAD-2157: remote access, Send, logs and backups on Spooky

Remote access (PAD's key-only server on the machine), finding the machine, Send to machine of an update's changed
files, status, logs, a replay's reading of them, backup and restore of the settings, audits and high scores, and a
restart, on Spooky's Linux games. Proven on 2026-12-16 with Spooky's real Scooby-Doo update (`v2025.12.01.09.scooby`),
installed **the way the game's own update menu installs it** and started by **the machine's own login profile and
sway config** (from the Scooby base image), with the **real Unity game program** running headless, and the app's own
code on the client side: 15 of 15 checks pass. Scripts and logs: `2026-12-16-pad-2157-spooky-remote-access/`.

## What a Spooky machine gets

Scooby-Doo, Beetlejuice, Evil Dead, Texas Chainsaw, Legends of Tera, Halloween and Ultraman run on an x86-64 PC
with Debian or Ubuntu (systemd). tty1 logs in as the game's user (`norville` on Scooby), and that login's
`~/.profile` installs a waiting update and starts `sway`, whose config runs `/game/code/uptest/main.x86_64` once.
The user may run anything with `sudo` and no password, and the root is read-only (`unlock-root` / `lock-root`). The
game's update, a `.scooby` / `.beetlejuice` / … on a USB stick, is unpacked into `/game/update` by the game and
copied whole into `/game/code/uptest` by the profile at the next start: that is how remote access goes on. Nothing is
reinstalled, and no settings or scores are touched.

- **Payload** (`core/ssh_spooky.py`, `plugins/spooky/remote_access.py`): the game program's place
  (`main.x86_64`) takes PAD's 4-line launcher; the game's own program goes beside it as `pad-game.x86_64`; `pad-run`
  and a `padssh/` folder go with them. The folder holds the x86-64 Dropbear 2025.88 and SFTP server JJP uses
  (password logins compiled out), the shared start script, the trusted keys, the game's name and `pad-boot`.
  `pad-run` runs `pad-boot` as root, then starts the game's program from `/game/pad/ra`, a folder of links to the
  game folder with the program hard-linked in under its own name, run from the game folder. Unity finds its
  `main_Data` beside the program's name, and the game's own absolute paths (`/game/code/uptest/.backup_file`) are
  unchanged. While `/run/pad-hold` is there it waits, then starts the game again. `pad-boot` makes the root
  writable, puts the server in `/usr/local` and the keys in `/root/.ssh`, masks the machine's own server
  (`ssh.service` / `sshd.service`, for this start-up only), starts PAD's (host keys made on the machine in
  `/var/lib/pad/dropbear`), and makes the root read-only again.
- **Off**: an update built with remote access off carries `pad-boot`'s off form: it stops PAD's server, removes its
  files, unmasks the machine's own server (and starts it if it was enabled), and removes itself. A project that never
  set remote access builds an update with none of this.
- **Send, care, scan** (`core/maker_machines.py`): a Spooky machine is told by `/game/code/uptest/main.x86_64`; its
  game's name is the one the update carries. A Send holds the game, ends it, writes the changed files with the root
  made writable around the writes (owner taken from the folder, room checked on `/game` too), and takes the hold
  away: the game starts again on the new files, with no reboot. Machine care's logs (`/game/logs`, Unity's and
  Godot's player logs, the stick's `pad_logs`, the journal, a report), settings backup and restore (audits,
  settings and high scores under `/game`, and the Godot titles' `app_userdata`; the old ones kept as
  `/var/lib/pad/game-settings.pad-old.tar`; folders keep their owners), and restart, all the same way.
- **Cannot take it, and why** (`core/maker_machines.py` `CANNOT`, shown on the Network tab and in the Write log):
  **America's Most Haunted, Rob Zombie, Domino's, The Jetsons**: the game runs on its own pinball board (pinHeck),
  not on a computer, so there is nothing that could run the server. **Total Nuclear Annihilation**: its updates are
  locked with a key PAD doesn't have.

## Bugs the proof found, fixed

- The settings backup built its folder list before moving to `/`, so `game/*.config` (Scooby's high scores) never
  matched and the backup left them out. It now moves to `/` first (`core/machine_care.py` `SPK_BACKUP`;
  `test_settings_restore_keeps_the_folders_owners` pins it).
- A first restore design (one folder refilled whole) would have wiped `/game`, and copying the backup over `/` would
  have made `/game` and the player's home root's. The restore now lists the backed-up folders, keeps the old ones,
  and unpacks with the folders' owners left alone; the client checks both owners after it.
- `pad-boot`'s stop line named Debian's units twice. Harmless, fixed.

## The proof

1. **Build** (`build.py extract`, then `build.py on|off`; `build-*.log`): the app's own Spooky Extract of the real
   update, then its Write with remote access on for a throwaway client key (the lightshow `CutlerBash.lightshow`
   changed, so a Send has one file of the game's own to carry); then off. The on update leaves a Send record of
   15 files; the off update none.
2. **Machine** (`prove.sh`): a stand-in machine in its own network namespace: an overlay root (read-only, as the
   machine's), `/game` on its own file system, the user `norville` with password-less `sudo`, and the machine's own
   `.profile` and sway config from the Scooby base image. Stand-ins (logged): `reboot`, `systemctl`, `unlock-root` /
   `lock-root` (remounts), `uname -r` (the machine's kernel name, which picks sway), and `sway`, which runs its
   config's `exec` lines with Unity's headless switches. The real `main.x86_64` runs headless; a watcher logs each
   start of the game program and from where.
3. **Factory boot**: the stock update unpacked into `/game/update`; the profile installs it into `uptest` and the
   stock game starts from `/game/code/uptest/main.x86_64`.
4. **Install on**: the PAD update copied to `/game/tmp` and unpacked into `/game/update`, and `.update_file`
   removed, as the game's update menu does; power cycle. The profile copies it in; PAD's launcher starts the server
   and then the game from `/game/pad/ra`.
5. **Client** (`client.py`, the app's own code): the checks below.
6. **Install off**, power cycle twice: the first start runs `pad-boot`'s off form, then the game; after that the
   game starts from `/game/code/uptest` as stock.

## Results (`client.log`)

| Check | |
|---|---|
| found on the network | pass |
| status | pass |
| send as a delta | pass |
| game restarted on it | pass |
| no reboot, no hold left | pass |
| root read-only again | pass |
| original kept | pass |
| owner kept | pass |
| second send no-op | pass |
| logs pulled | pass |
| replay reads them | pass |
| settings backed up | pass |
| settings restored | pass |
| game back, root ro, no reboot | pass |
| restart the game | pass |

The off update: port 22 refuses, PAD's server, keys and launcher are gone, the machine's own server is unmasked, and the game starts from `/game/code/uptest` as stock (`boot-4-install-off.log`, `boot-5-off-again.log`).

