# PAD-1997: one USB stick for a JJP machine (modes, remote access, key borrowing)

A JJP machine kept away from the workshop (Godfather 02.03 with Kiss the Ring)
gets everything from ONE hot-fix stick, and everything comes off again with a
second one. The PC next to it lends the security key and is the way in from
outside.

## What the stick is

Modes JJP tab, Write to USB stick, tick **Remote access and key borrowing too**
(install or remove). Code: `plugins/jjp/machinestick.py`.

```
hotfix/runme.sh          the game's Update USB hot fix runs this (dash, as root)
hotfix/machine/          remote access (dropbear) + the key client   (keysetup.py)
hotfix/modes/            the mode runtime + this title's modes        (custom_modes.py)
PC setup/                Set up this PC.cmd, Check this PC.cmd, pc_setup.ps1, authorized_keys.txt
READ ME FIRST - the machine and its PC.txt   the printable page for whoever is at the machine
```

Install runs `machine` then `modes`; remove runs them the other way round.
Each part checks its own sha256 list before it changes anything and refuses
with nothing changed on a mismatch. A failing part does not stop the next one;
the top log (`padstick_install.log`, on the stick and in `/jjpe/temp`) says
`<part>: done` or `FAILED`, then `ALL DONE` or `FINISHED WITH A FAILURE`.
The stick is PAD's (mark "PAD one-stick machine kit"), so a later modes stick
or one-stick replaces it, and anyone else's hot fix is refused.

## Our version number

`<Label> <content version> / PAD <app version>`, e.g.
`Kiss the Ring build 2a1e332f / PAD 1.750.1`.

* Label: the mode's game type, title-cased (small words lower case).
* Content version: `version` in the folder's title.cfg when set, otherwise
  `build` + the first 8 hex of a sha256 over the folder's files, so any change
  to the modes changes it.
* Written to `/jjpe/gen1/padmodes/version.txt` and to `build.json`
  (`label`, `content_version`, `content_sha256`, `pad_version`, `version_line`).

Where it shows:

* **On the machine**: a small grey line at the foot of the KtR high-score
  attract screen and of the game-type menu (both flippers in attract). The
  printed sheet tells the reader where. Drawn by `jjpmodes.c` (`draw_version`).
* **Status** (Machines): rows "Custom modes" (the line, " (switched off)" when
  off) and "Key borrowing"; "From PAD on this card" lists both parts.
* **Grab logs**: `version.txt`, `build.json`, every install log.
* **A later stick** logs `replaces: <old line>` (or "nothing (first install)")
  in `padmodes_install.log`; remove logs `removes: <line>`.
* **Send** says "Custom modes on the machine now: X. After this Send: Y."

## Logs

Kept today, all in `/jjpe/temp`: `game.log` (the game's own), `jjpmodes.log`
(the mode runtime), `padkeyclient.log`, the install logs, and
`pad_health.log` / `pad_crash.log`. `/jjpe/temp` is its own ext4 partition on
the machine, so these already survive a power cycle.

New: `padboot.log` gets one line per game start (the version, or "no PAD
custom modes"). At each game start `padmodes.sh` caps every PAD log and
`game.log` at 2 MB: a bigger one is copied to `.1` and emptied in place
(copy-truncate, because the game keeps `game.log` open). At most about 2 x 2 MB
per log. Grab logs collects `/jjpe/temp/*.log*`, so the `.1` files come too.

## The PC (once)

"Set up this PC" (self-elevating PowerShell, log in
`%ProgramData%\PAD\pc_setup.log`):

* Installs Windows' OpenSSH Server; passwords and keyboard-interactive off,
  keys only; the trusted keys are the writing PC's PAD key and its own
  `~/.ssh/id_*.pub`; Windows' own allow-all rule off, ours allows port 22
  from Tailscale addresses (100.64.0.0/10) only; starts with Windows.
* PAD's key server starts at sign-in (HKCU Run "PAD Key Server", hidden).
* Never sleeps or hibernates on mains power.
* Says whether Windows signs in by itself after a power cut. It does not
  switch that on (it stores a password); if the PC is not set to, someone has
  to sign in after a cut before the machine gets its key.

"Check this PC" reports the same without changing anything (Tailscale address,
key server at sign-in, key plugged in and shared, remote login state).

### Reaching the machine from outside

Tailscale to the PC, then the house network to the machine:

```
<remote login> -L 2222:<machine's address>:22 <user>@<PC's Tailscale address>
```

then add `127.0.0.1:2222` as the machine in PAD (Machines). Status, Grab logs,
settings backup, restart and Send all work through it.

## When the PC is off

The machine boots; the game finds no key and shows SECURITY KEY MISSING. The
key client keeps asking every few seconds. When the PC is back (on, signed in,
key server running) it attaches the key and the game picks it up on its next
rescan; no visit needed. The sheet says to wait a minute, then power-cycle
after 5. The machine finds the PC again even if its address changed: the client
asks the whole network by broadcast and remembers the last PC that answered.

## Two borrowers, one key

The key server lends the key to one borrower at a time, and whoever has it
keeps it. The other is told "in use by ..." (its log says so) and asks again
every few seconds, so it gets the key within seconds of it being freed.

The machine holds the key the whole time it is on. For the workshop PC to borrow it:

1. Switch the machine off (or, over the remote login to the machine, stop its
   key client: `systemctl stop padkeyclient`, then write the port to
   `/sys/devices/platform/vhci_hcd.0/detach`). "Take back" on the PC's key
   server window frees it too, but a running machine asks again within
   seconds and may win.
2. The workshop PC's PAD borrows it (Emulate tab, key from the network).
3. When it is done it lets go (or closes PAD's emulator). Switch the machine
   on, or `systemctl start padkeyclient`: it takes the key back by itself.

## Key in the PC versus key in the machine

* **Key in the PC (this setup).** The machine runs only while the PC is on,
  signed in and on the network. In exchange the key can also be lent to the
  workshop PC (testing on the emulator with the real key), and if the machine is ever
  damaged or moved the key stays safe on the PC.
* **Key in the machine (keyshare: the machine lends it).** The machine never
  depends on the PC, so a power cut or a sleeping PC can never stop it; the workshop
  can still borrow the key, but only while the machine is on, and while it has
  it the machine cannot play.

For a machine at someone else's house the safer default is the key in the
machine; this ticket asked for the key in the PC, and switching later is one
stick (remove, then a remote-access-only stick) plus moving the key.

## Proven on the emulator (Godfather 02.03, hidden, muted)

* Stock root (fresh overlay) + the stick run as the game's hot fix runs it:
  `ALL DONE`; 97 paths written; the game's start scripts edited only at the
  anchor.
* Boot: `jjpmodes.log` "installed: Kiss the Ring build 2a1e332f / PAD
  1.750.1"; the line drawn on the game-type menu and the KtR high-score screen.
* A full stop and start with the root kept: `padboot.log` has both starts; a
  2.2 MB `game.log` became `game.log.1` and an empty `game.log`.
* The stick's dropbear in the jail: PAD (Windows) connected, Status showed
  "Custom modes" and "Key borrowing", Grab logs got 18 files incl. padboot,
  game.log.1, version.txt and every install log.
* The installed key client, from the rig, against this PC: listed and
  attached a key over USB/IP from the other host (a stand-in key so the rig's
  own key stayed put); the real PAD key server on this PC answered its
  directory from the rig.
* The remove stick: every path the install wrote is gone or as stock, the
  start scripts match stock, `/etc/systemd` has nothing of PAD's.
* PC setup: the script parses; "Check this PC" on a developer PC found the
  Tailscale address, the key server at sign-in and the key shared. The admin
  half was not run on a real PC (it installs a Windows feature and changes the
  firewall).

## Not provable on the emulator, and how the stick fails safe

* The game's own hot-fix menu on a real cabinet (the rig runs the script the
  same way, `dash runme.sh` as root, but not from the service menu).
* systemd starting the remote login and the key client at boot (the rig has no
  systemd in the jail; the units are written and checked by tests).
* The real vhci-hcd attach (the kernel module is checked on the machine before
  anything is changed: no module, nothing changed).
* The admin half of the PC setup on the actual PC.

Fail-safe: each part verifies its files first and changes nothing on a
mismatch; remote access goes first, so a failure in the modes part still
leaves a machine we can reach and fix; the runtime is only preloaded when its
file is there and the modes are not switched off, and a runtime the loader
cannot load is skipped, so the game starts stock; the off stick and the remove
stick both give the stock game back without a reinstall.

## Order

The stick that goes in the post is written after PAD-1996 ships (its
runtime changes go into the same `jjpmodes.so`).
