# PAD-2157: remote access, Send, logs and backups on Spooky's P-ROC titles

Rick and Morty and Alice Cooper's Nightmare Castle are Spooky's two P-ROC games: a Python game on an x86-64 PC
running Linux, updated by the machine's own `codeupdate` from an encrypted `.pkg` on a USB stick. This proof runs
the app's own code against a stand-in of each machine built from its real factory image, through the real
update, the real start-up chain and seven power-ups.

Files here: `build.py` (the app's Extract and Write of the real update), `prove.sh rm|ac` (the stand-in and the
power-ups, as root in WSL), `client.py rm|ac` (the app's scan, status, Send, logs, replay and settings backup
and restore), and `standin/` (the few machine programs a WSL box lacks: systemctl, the console login, startx,
the game program, and stubs for reboot, pacman and the firmware tools).

## What a P-ROC machine gets

The update PAD builds with remote access on carries a `padssh/` folder (PAD's key-only Dropbear and SFTP server,
the trusted keys, and its start scripts). As the update goes on, `pad-install` runs as root: on Rick and Morty
from the update's own `run-on-update.sh` (PAD adds one line at its top), on Alice Cooper from PAD's launcher in
`uptest/main.x86_64`, which the console login starts as root. It copies `padssh/` to `/usr/local/lib/pad` and
installs a start-up service, `pad-remote.service`. At each start-up that service waits out an update in progress,
turns everything off again if the game folder no longer holds `pad-install` (a stock update went on), brings up
the network if the machine has none, starts PAD's server, and while a Send holds the game it stops the console
login (and so the game), starting it again after.

With remote access off, the next start-up stops PAD's server, takes its files and keys away and gives the
machine's own SSH server back. A stock update does the same at its next start-up.

## Machine facts read from the real images

- Rick and Morty: `/game` is a link to `/home/game/`, a disk of its own; the system disk is read-only. The game
  runs as `launch` (home `/home/game/images/launch`, login shell `/usr/sbin/startgame` → `startx` →
  `~/.xinitrc` → `~/.local/rmstart.sh` → `python RMGame.pyc`). Its `codeupdate` copies the settings to the
  stick, empties `/game/RickAndMorty`, unpacks the package, runs `run-on-update.sh`, copies the settings back,
  and makes the folder `launch`'s, 750 (config/ 770).
- Alice Cooper: the game runs as root (home `/game`) from `/etc/X11/xinit/xinitrc`, copied from the update:
  `uptest/main.x86_64` (the display, a Unity program) and `python2 ACGame.py`. Its `codeupdate` empties
  `/game/code` and unpacks the package; it runs nothing of the update's and sets no modes.

## Bugs the proof found, fixed

- A settings restore on Rick and Morty failed: tar 1.35 will not write through a link onto another disk
  ("Invalid cross-device link"), and `/game` is one. The restore and its roll-back now unpack each top folder
  inside the folder it really is (`machine_care.SPK_UNTAR`).
- The restore's folder list ended on a test that is false on Rick and Morty, which stopped the restore under
  `set -e`. It is an `if` now.
- A Send left Rick and Morty's files 644 where its own update leaves them 750 (config/ 770), and Alice Cooper's
  644 where PAD's package gave them their own mode. A Send now gives each file the mode its update would.
- Alice Cooper's update was written to the stick under the wrong name; it is `ac-gamecode.pkg`, Rick and Morty's
  `rm-gamecode-YYYYMMDD.pkg`.

## The proof

Each title, in turn: the stock update installed on a factory machine (power-up 1: the stock game runs, port 22
refuses); PAD's update with remote access on (power-up 2: PAD's server answers, started by the service); the
client checks below; power-up 3 (still answers); PAD's update with remote access off (power-ups 4 and 5: port 22
refuses, the machine's own SSH units unmasked); on again (power-up 6: answers); the stock update (power-up 7:
refuses, the service turned itself off).

## Results (`rm-client.log`, `ac-client.log`)

| Check | Rick and Morty | Alice Cooper |
|---|---|---|
| found on the network | pass | pass |
| status | pass | pass |
| send as a delta | pass | pass |
| game restarted on it | pass | pass |
| no reboot, no hold left | pass | pass |
| root read-only again | pass | pass |
| original kept | pass | pass |
| owner kept | pass (launch 750) | pass (root 666, as its update left it) |
| second send no-op | pass | pass |
| logs pulled | pass | pass |
| replay reads them | pass | pass |
| settings backed up | pass | pass |
| settings restored | pass | pass |
| game back, root ro, no reboot | pass | pass |
| restart the game | pass | pass |

Power-ups 1 to 7 behaved as above on both titles.
