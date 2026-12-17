# PAD-2157: remote access, Send, logs and backups on Dutch Pinball's The Big Lebowski

The Big Lebowski is a PyInstaller game on an x86-64 PC running Arch Linux. tty1 logs the user `dp` in by itself,
`startx` runs dp's `~/.xinitrc`, which runs `~/game/run.sh`, which runs `<version>/start` for the version named in
`~/game/version`. The operator updates it from a USB stick: the game's own updater unzips `TBL-v<version>.zip` into
a new version folder, and the version menu picks it. This proof runs the app's own code against a stand-in built
from a real machine's disk image (`TBL_justin_113_v10.img`, game 1.13), through the real update and five power-ups,
and runs PAD's start program on the PAD-Runtime rig with the real game.

Files here: `2026-12-17-pad-2157-dp-remote-access/build.py` (the app's Extract and Write of the real 1.15 update,
with remote access on and off), `prove.sh` (the stand-in and the power-ups, as root in WSL), `check.py` (who may log
in), `client.py` (the app's scan, status, Send, logs, replay and settings backup and restore), `standin/` (the
login chain, the game stand-in, the updater's steps) and `logs/`.

## What the machine gets

The machine's own SSH server is on in its image, and `dp` can log in with a key. The updater runs nothing of the
update's, so the update PAD builds with remote access on replaces `start` with a short start program of PAD's and
keeps the game as `start.game`. Each game start, as dp:
- writes the trusted keys to dp's `authorized_keys`, each held to a gate (PAD's own `pad-gate`) that lets a key in
  only while the version folder that put it there is the one `~/game/version` names;
- with remote access off, takes PAD's keys out again;
- while a Send holds the game (`/tmp/pad-hold`), waits, then starts the game;
- runs `start.game` with `dp-selfpath.so` preloaded (below).

PAD logs in as dp, not root. The places PAD keeps its own state (`/var/lib/pad`, `/run/pad`, `/var/run/pad`, and
the Send's screen scripts) map to dp's own folders.

Alice's Adventures in Wonderland can't take it: it ships only as a Clonezilla installer that wipes the machine's
disk, with no game update to carry it. The app says so when it is handed one.

## Found on the rig: the game can't always open itself

On the PAD-Runtime rig (the real game 1.16 with remote access on, slot 6), `start.game` often stopped at once with
"Cannot open self". Its PyInstaller 2 loader reads its own path with `readlink("/proc/self/exe")` into a stack
buffer it never clears and never ends with a 0; under its stock name the stack happens to be clean. PAD's start
now preloads `dp-selfpath.so` (source `resources/remote/dp-selfpath.c`), which ends each readlink result with a 0.
With it, the game started every time, and a Send's hold stopped and started it again 8 times out of 8, with no
leftover processes (`logs/rig-boot.log`).

## The proof

- Power-up 1, the stock 1.13 machine: the stock game runs, PAD's key is refused, no PAD key lines
  (`boot-1-install-on.log`, which then installs PAD's 1.16 with remote access on).
- Power-ups 2 and 3: dp logs in with PAD's key, 2 key lines; the client checks below run between them.
- Power-ups 4 and 5, PAD's update with remote access off, after the operator deletes the on version: refused, no
  key lines.
- Power-up 6, on again: in.
- Power-up 7, the stock 1.15 update: the version menu names a folder with no PAD start, so the gate refuses PAD's
  key and the first login try strips the keys (the scan still sees the server, with the game unnamed).

## Results (`logs/client.log`, `logs/boot-*.log`): 14 of 14 pass

| Check | The Big Lebowski |
|---|---|
| found on the network | pass, by the app's own scan, game named, 5.3 s |
| status | pass (user dp, tbl 1.16, Arch Linux, room on /home) |
| send as a delta | pass: 1 changed file, 485 bytes |
| game restarted on it | pass, through PAD's start |
| no hold left | pass |
| original kept | pass |
| owner kept | pass (dp 664) |
| second send no-op | pass |
| logs pulled | pass (run.log, the Xorg logs, the journal, the settings database) |
| replay reads them | pass: says Dutch games don't record games where PAD can read them |
| settings backed up | pass (the game's `database/` folder, 19 files) |
| settings restored | pass, owners kept, the folder as it was kept on the machine |
| game back, no new login | pass |
| restart the game | pass |

## Fixed by the proof

- The Send's screen scripts went to `/run/pad-send-screen`, which dp can't write: they now go to dp's own folder.
- A trusted-keys file without a line break at its end lost its last key: PAD's file now always ends with one.
- A Send wrote a changed game file as 644 where the machine had it 664: a file the update replaces now keeps the
  mode it has on the machine.

## Not covered

- Under the multi-boot menu, `~/game/version` keeps naming the menu's folder, so the gate refuses PAD's key. A
  machine with remote access is updated the single-version way.
- The game is stood in for in the power-up proof (no P-ROC board); the real game ran with PAD's start on the rig.
