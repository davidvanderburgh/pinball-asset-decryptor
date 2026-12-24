# PAD-2383: remote access, Send and the score feed on Chicago Gaming machines

Proven with the app's own code on the five installer images: Medieval Madness 3.00, Attack From Mars, Monster Bash,
Pulp Fiction 1.0.2 and Cactus Canyon 1.13. No real machine was used.

Files here: `2026-12-24-pad-2383-cgc-remote-access/realwrite.py` (the app's Write), `run2.sh` (the boots),
`prove2.sh` (the games on the emulator), `machine.sh`, `in.sh` and `client.py` (the stand-in machine and the app's side
of it), and `mm-client.log` (that run's result).

## Machine facts read from the cards

- All are a BeagleBone Black, which has a wired network socket. The games never use it.
- Medieval Madness, Attack From Mars, Monster Bash and Cactus Canyon 1.13 are Debian 7. The first program the board
  starts is the game's own `init.sh`, which runs `service.sh`. No service of the system's ever starts.
- Pulp Fiction is Ubuntu 12.10 (upstart). `/etc/rc.local` runs `/home/ubuntu/startup.sh`.
- Cactus Canyon 1.1.7 is a different system (`/opt/pin`). PAD refuses remote access and the feed on it.
- The Debian games' root password is empty and their own server allows that. It is off as shipped and PAD never
  starts it. PAD's server takes trusted keys only.
- Settings, audits and scores are in a memory chip, so there is nothing to back up as files.
- Nothing starts a game again once it ends, so PAD's boot script does it when a Send lets go of the hold file.

## What was proven

| Check | Result |
|---|---|
| Real Writes with remote access and the feed on, all five | pass |
| Boots of the written cards in QEMU, twice each with a power cut between, all five: address by DHCP, server answers | pass |
| Whole two-player games on the emulator, scores posted once: MM 156090/156090, MB 720000/720000, AFM 90000/90000, PF 4400/400, CC 139740/139740 | pass |
| MM with nothing listening at the address: the game plays to its end | pass |
| MM built with both off, or turned on and off again: 60,703 files, none differ from stock | pass |
| The app against a stand-in running the written MM card: 11 checks (a strange key refused, status, Send, game started again, second Send has nothing to do, a Send that takes the feed off, logs, restart) | pass |

The scores on the machine's screen were compared with the posted ones by eye on Monster Bash and Attack From Mars.

## Limits

- In the stand-in the login went through a test server using the card's own trusted keys, file helper and shell. PAD's
  bundled server was only shown to start and answer on the written cards; no full login was made to it.
- Pulp Fiction built with both off was not compared with stock.
- On a real machine, still to see: that a cable reaches the board's socket, and that the machine gets an address and
  shows up in My Machines.
