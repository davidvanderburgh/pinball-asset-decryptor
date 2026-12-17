# PAD-2157: remote access, Send, logs and backups on Pinball Brothers

Remote access (PAD's key-only server on the machine), finding the machine, Send to machine of an update's changed
files, status, logs, a replay's reading of them, backup and restore of the settings, audits and high scores, and a
restart, on a Pinball Brothers machine. Proven on Queen 2.1G (`clonezilla-live-queen20d.iso`'s root with
`pbq0210G.upd`) with the app's own code, end to end, on 2026-12-16: 13 of 13 checks pass. Scripts and logs:
`2026-12-16-pad-2157-pb-remote-access/`.

## What a Pinball Brothers machine gets

Alien, Queen and ABBA run on an x86-64 PC with Buildroot and busybox init (`/etc/init.d/rcS` runs every
`S??*` in order). The game is `/game/<title>` (`gamedir=` in `S02pinprog`, or `/etc/pinball.conf`), run by two
loops that are the init scripts themselves (`S02pinprog fork_program` runs pinprog, `S11vidprog fork_program`
vidprog); its settings, audits and scores are the game folder's `nvram/`. Its GAME UPDATE (`S12zupdate.sh`)
unpacks a `pb*.upd` from the USB stick over `/` as root, then runs `/tmp/<stick path>.install.sh` if the update
brought one. Pinball Brothers' own updates change system files this way, so the update is how remote access goes
on: no reinstall, nothing of the settings or scores touched.

- **Payload** (`core/ssh_pb.py`): the x86-64 Dropbear 2025.88 and SFTP server JJP uses (password logins compiled
  out), the shared start script as `/usr/local/sbin/pad-sshd` (host keys made on the machine in
  `/var/lib/pad/dropbear`), `/root/.ssh/authorized_keys` (0600, folder 0700), `/etc/init.d/S49padsshd`, and the
  install hook that starts the server in the same boot (rcS listed the scripts before the update unpacked).
- **The machine's own server**: Queen ships OpenSSH (`S50sshd`) open to root with a password, with host keys from
  the factory image. While remote access is on, `S49padsshd` moves `S50sshd` to `/var/lib/pad/stock/` (rcS skips a
  script that is gone) and stops it, so only PAD's key-only server answers. `/root` is 0775 on the image and
  Dropbear refuses keys under a group-writable home, so the hook takes group write off and remembers the old mode.
- **Off**: an update built with remote access off carries `S49padsshd`'s off form: it puts `S50sshd` and `/root`'s
  mode back, starts the stock server, and removes PAD's files and itself. A project that never set remote access
  builds an update with none of this.
- **Build** (`plugins/pb/pipeline.py`, `plugins/pb/remote_access.py`): the PB Write adds the members after the
  game files and leaves a **Send record** beside the update (`<upd>.pad-send/`, the JJP format with
  `maker='pb'`): the changed game files and the remote access files, and the unchanged pinprog and vidprog as the
  install's identity.
- **Send, care, scan** (`core/maker_machines.py`): how to tell a PB machine (`S02pinprog` and `/game`), its game's
  name, its loops and game programs, are kept in one place beside JJP's; Send's hold, restart and resume, Machine
  care's status, logs (`/mnt/log/*.log`, syslog, vidprog and Xorg logs, `pinball.conf`, dmesg, a report),
  settings backup and restore (`nvram/` refilled with the game held, old contents kept as
  `/var/lib/pad/nvram.pad-old.tar`, every file checked, rolled back on a mismatch), and the scan's game name
  read from it. A backup from another maker's machine is refused.
- **Not on a PB machine, and why**: announcing itself by name (no avahi or python3 on its system; the scan finds
  it by logging in); the game recorder, a game replay and the machine's own reports (PAD's PB modes don't record
  games). **Predator** can't take remote access at all: its updates only carry `opt/game`
  (`core/maker_machines.py` `CANNOT`), and the Network tab and the Write log say so.

## The proof

1. **Build** (`build.py on|off`, `build-on.log`, `build-off.log`): the app's own PB Extract of `pbq0210G.upd`, one
   changed sound (`Service_Down.ogg`, bytes appended), remote access on for a throwaway client key; then off.
   The on update carries the sound, the five remote access files, `S49padsshd` and the install hook (mode 755/600,
   owner 0:0); Send record of 7 entries. The off update carries the off `S49padsshd` and its hook, no record.
2. **Stand-in machine** (`prove.sh`, `prove.log`, `boot-*.log`): Queen's real root, read-only, under a writable
   overlay kept across "power cycles" (each boot: every process killed, `/tmp`, `/run`, `/proc`, `/dev` new), in
   its own mount, UTS and network namespaces (192.168.78.50; the client at .1 in another; nothing on the host's
   network). Each boot is the machine's **own `/etc/init.d/rcS`**, with its hardware scripts (repartition, udev,
   sound, watchdog, network, cron, syslog, finish) set aside; it runs `S02pinprog`, `S11vidprog`,
   `S12zupdate.sh`, `S49padsshd` when present and `S50sshd`. The USB stick is a folder with the update and
   `nomount` (the update script's own premounted case). The real pinprog and vidprog need the I/O board, so after
   rcS the machine's own init scripts stop them and start a stand-in in their place, which logs which
   `Service_Down.ogg` it sees.

| Boot | Port 22 answers | What the machine has |
|---|---|---|
| 1 factory | `OpenSSH_8.1` | the stock server running; no PAD files; `/root` 0775 |
| 2 the on update on the stick | `dropbear_2025.88` | update unpacked by `S12zupdate.sh`, install hook started PAD's server in the same boot; `S50sshd` moved to `/var/lib/pad/stock/` and not run; `/root` 0755; the game sees the changed sound |
| 3 plain | `dropbear_2025.88` | `S49padsshd` started it; no stock server |
| 4 the off update | `OpenSSH_8.1` | PAD's files and `S49padsshd` gone, `S50sshd` back and running, `/root` 0775 again |
| 5 plain | `OpenSSH_8.1` | as the factory |

3. **Client** (`client.py`, in `prove.log` after boot 3): WSL Python with the app's code, its own throwaway key.
   Setup puts the update's original sound back and restarts the game (the machine as installed with remote
   access alone). Then:

| Check | Result |
|---|---|
| found on the network (the app's scan, no address given) | 192.168.78.50, `SSH-2.0-dropbear_2025.88`, lets in, game queen |
| status | Game queen, System Buildroot 2020.02.8, uptime, room on the disk, "Remote access" from PAD |
| Send as a delta | "Sent 1 changed file (10.4 KB) to the machine; the game restarted on them." sha1 on the machine = the record's |
| game restarted on it | both loops started the stand-in again, which sees the new sound |
| original kept | the ledger says "saved"; `/var/lib/pad/send/orig/...` is the sound that was there |
| second Send | "The machine already has this build: nothing to send." |
| logs | report, pinprog/vidprog/stand-in logs, Xorg log, pinball.conf, dmesg, the nvram backup |
| a replay reads them | maker pb; it says the logs have no games, and why |
| settings backed up | `nvram/queen.nvr`, game queen, maker pb |
| settings restored | after a change and a stray file: every file as backed up, the old ones kept in the tar |
| game back after restore | the loops started the game again |
| restart the game (Machine care) | `PAD_SEND_RESTARTED`, both programs new |
| a JJP backup on this machine | refused: "That backup is from a Jersey Jack Pinball machine and this one is a Pinball Brothers machine." |

Announce: `none` (no avahi, no python3 on Queen's system), as above.

Only Queen's root was booted: Alien's cached root was not mountable on the rig that day (a partial prepare), and
PAD has no ABBA restore image. Alien and ABBA updates are the same `pb*.upd` gzip tar, and Alien's own
`pbap412.upd` changes `/etc/init.d` the same way, so the adapter makes no Queen-only assumption: the game folder
is read from `S02pinprog`/`pinball.conf`, never named.
