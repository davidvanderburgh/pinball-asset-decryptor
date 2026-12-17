# PAD-2157: remote access, Send, logs and backups on American Pinball machines

American Pinball's games (Legends of Valhalla, Houdini, Hot Wheels, Oktoberfest, Bonus Barbecue, Galactic Tank
Force) are Python games on an x86-64 PC running Arch Linux, updated by the machine's own `codeupdate` from an
encrypted `.pkg` on a USB stick. This proof runs the app's own code against a stand-in of a Legends of Valhalla
machine, through the real update, the machine's own start-up chain and seven power-ups.

There is no American restore image. The stand-in is built from the machine's own system files that American ships
inside its Legends of Valhalla update (its `os_files/` folder: the X start file, the game loop, the root-disk
helpers, the network helper and the package unpacker), on this Linux's own root.

Files here: `2026-12-17-pad-2157-ap-remote-access/build.py` (the app's Extract and Write of the real update),
`prove.sh` (the stand-in and the power-ups, as root in WSL), `client.py` (the app's scan, status, Send, logs,
replay and settings backup and restore), `standin/` (python, which runs the launcher's top lines in real Python;
the update's steps), and the results, `lov-client.log` and `lov-power-ups.log`. The console login, systemctl,
startx and stubs are the Spooky P-ROC proof's.

## What an American machine gets

The machine's updater runs nothing of the update's and keeps no file's mode (every file lands 644). So the update
PAD builds with remote access on carries a `padssh/` folder (PAD's key-only Dropbear and SFTP server, the trusted
keys, and its start scripts) and one short block in the game's launcher (`launcher.py`; `houdini.py`;
Oktoberfest's `oktoberfest/oktoberfest.py`), just before its `if __name__ == '__main__':` line. The console login
runs the game as root, so each game start runs `padssh/pad-install` as root. It copies `padssh/` to
`/usr/local/lib/pad`, notes the game folder it came from there (`src`: each title has its own folder, such as
`/game/legends`), and installs a start-up service, `pad-remote.service`. When nothing changed, it does nothing.

At each start-up that service:
- waits out an update in progress;
- turns everything off again if the game folder no longer holds `pad-install` (a stock update went on);
- brings the network up the machine's own way (`netup`) when the operator didn't turn it on for the game;
- starts PAD's server;
- while a Send holds the game, stops the console login (and so the game), and starts it again after.

With remote access off, the next game start stops PAD's server, takes its files and keys away and gives the
machine's own SSH server back. A stock update does the same at the next start-up.

A Send record names the game's files by a placeholder for the game folder; the Send fills it in with the folder
the machine noted, and refuses (saying to install an update with remote access on from a USB stick once) when the
machine noted none.

## Machine facts read from the machine's own files

- `/` is read-only (`unlock-root` and `lock-root` remount it); `/game` is a writable disk of its own.
- tty1 logs root in (`agetty --autologin root`); `/usr/bin/gamelauncher` runs `startx` again and again; the X start
  file runs `python2 /usr/bin/codeupdate` when `/game/.doupdate` is there, else `python2 launcher.py` in
  `/game/legends`, logging to `/game/log.txt` (`rotategamelog` keeps the old ones) and `/game/xlog.txt`.
- `codeupdate` empties `/game/legends`, has `/usr/bin/pkgprocess` decrypt and unzip the package, moves it in, and
  links `local_config` and `config.yaml` to `/game/local_config`, where the game keeps its settings (all titles).
- The network comes up only when `/game/.network` is there (`netup`: `dhcpcd` on `enp1s0`).

## The proof

The stock update installed on a fresh machine (power-up 1: the stock game runs, port 22 refuses); PAD's update with
remote access on (power-up 2: the game's start ran `pad-install`, PAD's server answers, the game folder noted is
`/game/legends`); the client checks below; power-up 3 (still answers); PAD's update with remote access off
(power-ups 4 and 5: port 22 refuses, `/usr/local/lib/pad` gone); on again (power-up 6: answers); the stock update
(power-up 7: refuses, the service turned itself off).

## Results (`lov-client.log`, `lov-power-ups.log`): 15 of 15 pass

| Check | Legends of Valhalla |
|---|---|
| found on the network | pass (by the app's own scan, with the game named) |
| status | pass (American Pinball, Arch Linux, room on /game) |
| send as a delta | pass: 1 changed file, 26 bytes |
| game restarted on it | pass, with PAD's start line still in |
| no reboot, no hold left | pass |
| root read-only again | pass |
| original kept | pass |
| owner kept | pass (root 644) |
| second send no-op | pass |
| logs pulled | pass (log.txt and its old ones, xlog.txt, configure.txt, the journal) |
| replay reads them | pass: says American games don't record games where PAD can read them |
| settings backed up | pass (`local_config`) |
| settings restored | pass, the folder as it was kept on the machine |
| game back, root ro, no reboot | pass |
| restart the game | pass |

## Found by the proof

- The client's Python was stopped by the Send's hold, which stops the game by its process name (`python3` here).
  That is the stand-in sharing one process list with the client; on a machine the client is another computer. The
  proof runs the client's Python under a name of its own.

## Not proven here

The other titles' updates: their launchers and version files are read by the same code (unit tests:
`tests/test_pad2157_ap_remote_access.py`, and a run of `launchers()` and `identity_file()` on each real update),
and their machines share the system files above. Houdini's folder and Tank's 2026 Python 3 game are not stood up.
