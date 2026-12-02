# Remote access, made friendly (PAD-1427)

David: "make the setup of remote access way more friendly, especially for users who don't know what they're doing.
Modify an attached SD card with the push of a button and inject the remote access tooling; no secrets or keys to
enter, it's just stored in PAD (and survives app updates). On the connection, a scan button that finds and
remembers the machine so we don't enter the IP address. The manual steps can stay behind advanced settings."

## What the user does (Network tab)

* **Remote access** card: the machine's SD card in this computer's reader is listed (the same drive list the
  Extract tab uses, SD-sized drives only, the likeliest picked); **Set up remote access on this card** asks once,
  then does it. **Use a card image file…** does the same to an image, in place. There is nothing to type: the card
  trusts PAD's own key (`core/pad_ssh_key.py`, kept beside settings.json in the app's settings folder, so app
  updates keep it). Windows asks for administrator access to change the card.
* With a project open, **Keep remote access on cards I write from this project** (the PR #38 setting) is ticked
  for the user after a setup, since writing a card without it takes remote access off the machine again.
  The public-keys box for the user's own SSH programs, with its warning, is under **Advanced**.
* **Your machine(s)** card (Send to machine): **Find my machine** scans the home network and remembers every
  machine that lets PAD in, each by its identity and game (David, while this was being built: "I can have MANY
  machines on my network (deadpool, guardians, bond, etc.) so I need a way to connect to a specific one").
  With one it reads "Your machine: Deadpool LE at 192.168.1.57"; with several, **Send to** picks the one Check
  connection and Send an image use. **Send to machine on the Write tab picks the machine that runs that card's
  game by itself** (the one known machine whose `/games/game` names the card's game), else the one picked.
  Devices that answer but don't let PAD in are listed greyed only when no machine does. Typing an address and
  Forget this machine (the one picked) are under **Advanced**.
* The tab no longer needs a project (`rail_needs` "none"): setting up a card and finding the machine don't.

## How

* `core/remote_setup.py` `set_up(path)`: works on an image file or a raw device (`ssh_spike3.open_stream`:
  `RawDeviceFile` for a device). The system partition's plain filesystem (Spike 2 p2; Spike 3 through its LUKS
  volume, unlocked by the user's own board key, which `key_for` uses for a device as it has no file name for a
  per-card key) is copied to a scratch file, `ssh_card.prepare_rootfs` adds and checks the files (the same code a
  build uses), the 1 MiB blocks that differ are written back, and the whole partition is read back and compared.
  The card's existing trusted keys are kept. Already set up and letting PAD in: nothing is written. The device
  write is held as a flash holds it (`_disk_offline_for_write`, `_locked_volumes`). Cancel works until the first
  block is written; after that it finishes, never half a card.
* `set_up_with_privileges`: a device when the app isn't administrator goes to the elevated flash helper as a new
  job, `mode: "remote_access"` (`elevated_flash._remote_access_helper`), with PAD's public key line in the job.
* `core/machine_scan.py` `scan()`: the /24 around each of this computer's private IPv4 addresses, port 22,
  128 at a time (0.6 s each), the SSH banner read; each SSH server is then logged in to with PAD's key and asked
  `readlink /games/game` (the game). Nothing is remembered by the scan itself.
* `pad_ssh_key` machines.json: `{"current", "machines": [{"address", "host_key", "game"}]}` (the PAD-1397 one-address
  file reads as a list of one). `remember_machine` matches by identity first, so a machine at a new address is the
  same entry, moved (still the one picked if it was); `select_machine`, `forget_machine`, `machine_for_game`.
* `remote_send.connect`: an address nothing answers at (`Unreachable`, now said after 5 s, not 15) that is the
  remembered machine is looked for by its identity (`machine_scan.find_moved`) and remembered at its new address,
  so Check connection and every Send survive the router handing out another address.

## Proof

* Stock `deadpool_le-1_16_0` 8G card copied; `set_up` on it: 4.0 s, 8 MiB blocks changed, all inside p2 (every
  other MiB of the card byte-identical to the stock image); `inspect_image` reads remote access on, trusting
  exactly PAD's key; a second press says it is already set up and writes nothing.
* That card booted in the PAD-1397 machine stand-in (`C:\tmp\PAD-1427\standin.sh`, the card's own rootfs under
  qemu-arm, its own `/etc/rc5.d/S30sshd`): the injected dropbear started from the card's own boot hook.
  From Windows, `machine_scan.scan` of the stand-in's network found it in 1.7 s, logged in with PAD's key and named
  the game `deadpool_le`; `remote_send.connect` to it worked; with the machine remembered at a dead address,
  `connect` found it again at its real one in 6.5 s and remembered it there.
* A scan of this PC's real home networks (two /24s) took 4.8 s.
* Spike 3: a stock `fallout_le-0_82_0` 64G card (sparse copy named `s3card.raw`, so only the user's own board key
  from `~/.pad` could open it, as for a plugged-in card): set up in 6.2 s through its LUKS volume, 10 MiB of the
  root filesystem changed, read back re-encrypted; it reads remote access on, trusting PAD's key; again: already.
* `tests/test_remote_setup.py` (17, the card ones under WSL with real e2fsprogs, the device path through
  `RawDeviceFile`), `tests/test_webui_network.py`, and the SSH/flash/send suites.

## The machine's screen during a Send (David: "what happens if we copy files over in the middle of a game?")

Before: a Quick Send uploaded while the game kept running, then killed it (Stern's "RESTARTING GAME" for a second, a
game in progress lost); a full Send stopped the game with nothing on screen until the reboot. Nothing on the
machine said PAD was there.

Now a Send holds the game the way the card itself does for an update: game_monitor (the card's restart loop) is
frozen with SIGSTOP and the game ended, and the card's own message screen runs: `boot_display` + `dprint`, which
Stern's updater uses for "APPLYING UPDATE PLEASE WAIT" (Spike 2 `/usr/local/bin`; Spike 3 `/games/spike3/bin` or
`/usr/local/spike`, same 4 lines x 16 characters). Every 2.5 s PAD redraws it from a heartbeat thread: "PAD IS
UPDATING / RECEIVING 42% / ETA 1H 20M / WIFI 5GHZ *" and, every other five seconds, "KEEP POWER ON / 4.2 OF 23.0 GB
/ 4.0 MB/S / SIGNAL 84% *" (PAD-1738, below), the mark moving while the connection is live. At the end:
"UPDATE DONE / RESTARTING GAME" and SIGCONT, so the card's own loop starts the game again (Spike 3's restart mark
taken off, as before); a full Send ends "UPDATE DONE / RESTARTING / THE MACHINE" and reboots.

A watchdog left on the machine (`/run/pad-send-screen/watch`) checks PAD's heartbeat: after 45 s of silence, if
nothing was changed yet it shows "CONNECTION LOST / NOTHING CHANGED / RESTARTING GAME" and puts the game back;
once files are changing (a full Send, or a Quick Send changing game files in place) it shows "CONNECTION LOST /
SEND AGAIN / FROM PAD" and leaves the game held rather than start it on half the files. A Send that stops short
with the connection fine (an error, Cancel) says the same, at once. The card's busybox has no `setsid`: the screen
and the watchdog are detached with `(trap '' HUP; exec ...)`.

Proof on the stand-in (the card's own rootfs and game_monitor under qemu-arm; `boot_display`/`dprint` replaced by
loggers, since the LCD can't draw there), driving the real `SshMachine` calls (`C:\tmp\PAD-1427\screen_proof.py`,
log in the ticket's artifacts as `machine_screen_proof.txt`): a Send held the game (game_monitor in state T, the
game gone), the screen counted 0 to 100 % with the mark moving every ~3 s, then the game came back through the
card's own loop; with the PC gone before any change the machine said CONNECTION LOST / NOTHING CHANGED and the game
was back 48 s later; with files changing it said SEND AGAIN FROM PAD and kept the game held.

**On the glass, in the emulator** (David: "show screenshots of what the game will show"): the Spike 2 rig now runs
the card's own `boot_display` and `dprint` before the game (`run_game.sh` PAD_PREGAME proof hook, never set by the
app) and `glshot.sh` photographed every message PAD sends (screen_text, exactly as sent): the Stern logo with
PAD IS UPDATING / RECEIVING 42% / LINK OK * / KEEP POWER ON and the other seven, all centred and legible
(artifacts: `machine_screen_sheet.png`, `machine_screen/`). Two rig gaps found and handled on the way, neither on
the machine: boot_display needs libpthread's symbol versions, which the machine's own Vivante libEGL brings in and
the rig's shim does not (the proof ran a copy with that one DT_NEEDED added); and the bridge had no
glPixelStorei, which boot_display calls for its one-byte font glyphs - glbridge.c now takes the unpack alignment
and sends rows at the host's 4-byte layout (the game's RGBA uploads go byte for byte as before). dprint reaches
boot_display through the FIFO /dev/boot_display.

## A clean, isolated update path (David: "I'm concerned about letting the game run while we are doing updates")

Every Send goes through `send_image`, and it holds the game first: right after the machine's partition layout is
read (one line from /sys), before the Send reads or changes any file of the card. Nothing of a Send runs beside a
game being played: not the Quick Send's check of the files the build changes, not the full Send's comparison of
every file (minutes of reading), not a single write. A game in progress ends at that moment (the game is killed,
as the card's own update and restart paths do; its loop frozen so nothing starts it again), and the machine's
screen says PAD IS UPDATING / CHECKING n% until the Send is done.

The game comes back only through the card's own loop, and only when that is safe: after the Send (Quick Send), a
reboot (full Send of system, game or boot files), NOTHING TO UPDATE when nothing differed, SEND STOPPED / NOTHING
CHANGED when the Send was refused or failed before its first write, or the watchdog when PAD went quiet before any
change. Once a write has begun, the game stays held until the Send finishes (or the machine says SEND AGAIN FROM
PAD). A multi-boot card's spare game partitions are mounted read-only for the comparison and made writable only
when the Send writes them; a Send that changes only those now holds the game too (it used to write them while the
game ran).

## How well a Send is moving, on the machine's screen (PAD-1738)

David: "i want the screen on the pinball machine while it's updating to show more than just percentage. ETA, speed,
connection type (5GHz , 2.4GHz) etc. so we have confidence it is moving well." The screen is still the card's own
four lines of sixteen characters, so it had two pages, each shown for two redraws (five seconds), until PAD-1782 (below):

    PAD IS UPDATING        KEEP POWER ON
     RECEIVING 18%         4.2 OF 23.0 GB
      ETA 1H 20M             4.0 MB/S
     WIFI 5GHZ *           SIGNAL 84%   *

- Speed and time left come from the byte counts the Send already reports (`SendPace`): the speed over the last
  20 s up to now (a Send that stops moving shows its speed falling, not its last good one), the time left from the
  last two minutes (steadier); "MEASURING SPEED" for the first five seconds of a phase, "WAITING" when nothing
  has moved for two minutes. Checking files keeps no percentage (it counts per partition) and says how long the
  Send has run instead ("4 MIN SO FAR").
- The link is the machine's CURRENT connection, never a scan (`LINK_PROBE`): the interface holding this login's
  address (dropbear's SSH_CONNECTION), else the default route's; Wi-Fi if it has `wireless`/`phy80211` in sysfs,
  then `wpa_cli signal_poll` + `status` (what wpa_supplicant already holds, as Machine care reads it), `iw dev link`
  and `iwconfig` where those are, and /proc/net/wireless for the signal. 2.4 / 5 / 6 GHz from the frequency; the
  signal as 2 x (dBm + 100) %; a wired link says WIRED and its speed. Read when the game is held and every 30 s
  (the 5 GHz option's helper can move the machine between bands). Anything it cannot tell says LINK OK, as before.
- Proof: the probe run by the Spike 2 card's own busybox under qemu-arm in a private namespace (Wi-Fi found by the
  login's address and by the default route, wired; only `signal_poll` and `status` asked of wpa_cli); the screens
  photographed on the Spike 2 rig through the card's own `boot_display` + `dprint` (Godzilla LE 1.16).

**One page since PAD-1782.** David: "we have all this horizontal real estate to show all of the metrics at once
under the logo ... i don't want text moving all over the place and we should have a constant animation character
to show progress (and a progress bar would be ideal)." The rig settled how wide the screen can go: `boot_display`
cuts every message into 4 lines of 16 characters and drops the rest, at its own font size and at `-font_height`
24 or 32 alike (a smaller font only shrinks the same 16 x 4 block). So a wider table cannot be drawn with the
card's own screen; the four lines became one page that never changes shape instead, every line a full sixteen wide
(so nothing re-centres) and every value in a fixed place:

    KEEP POWER ON  |
    [####------] 42%
    4.2/23G  3.9MB/S
    ETA 52M   5G 84%

- The spinner (`| / - \`) is always the top line's last character and turns on every redraw (2.5 s) while PAD is
  there; it stops when the connection does.
- The bar has ten cells of 10%, the percentage beside it. The amount is left-aligned and the speed right-aligned
  on line 3; the time left is left-aligned and the link right-aligned on line 4 (`5G 84%`, `2.4G 61%`, `WIFI 5G`
  when no signal is known, `LAN 100M`, `LINK OK`). The time left is `45S`, `18M`, then whole hours from 100
  minutes (`3H`).
- Checking files and getting ready keep their words on line 2 and how long the Send has run on line 3; the
  spinner and the link stay where they are.
- Every glyph used (`[ ] # - | / \`) is in the card's VeraMono, photographed on the rig.

