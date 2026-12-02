# PAD-1791: the Machine health page

David: "Machine health page: live switches, coils, boards and numbers".

## What it is

A full-page sheet over the Network tab, opened by the **Machine health** card (under Machine screen) or by
**Machine health** in a machine's menu on My machines. A picker at the top follows either the picked machine
(over remote access) or any emulator rig that has a game up.

- **What happens, live**: switch, coil, light-and-motor and game/mode marks, with name and time to the
  millisecond. Kind chips, a one-name filter, search, Pause.
- **Mode log** beside it, on the same clock.
- **Switches**: state now, hits and last change, sorted by the most recent change; dots on the rig's playfield
  picture where the title has one (lit = closed, ringed = changed in the last 1.5 s).
- **Coils**: fires and last fire. **Node boards**: answering, faults. Voltage is not on the bus; the page says so.
- **Numbers**: processor, memory, temperature, tick time, load and each custom mode's cost, as 10-minute charts.

## How the data comes

- `pad-rec.so` (the flight recorder) writes its records to the FIFO `/run/pad-rec.live` only while something
  reads it; it probes every 0.5 s with a non-blocking open, so with nobody watching it costs nothing. When a
  reader comes it says hello (`LIVE` id 1: counts since, game), the counts so far (`SWCOUNT`, `COILCOUNT`), the
  boards (`BOARD`), then the live records; a heartbeat twice a second; `LIVE` id 2 counts what was dropped.
- The page's shell scripts (`core/machine_health.py`): `REC_SCRIPT` makes the FIFO and `cat`s it, `SAMPLE_SCRIPT`
  reads `/proc` (shell builtins only), `/run/pad-health.now` (the runtime's own numbers) and new lines of
  `mode.log` every 2 s. A pidfile lets the next view, or `STOP_SCRIPT`, end an older one; a sleeper ends it by
  itself after 30 minutes.
- Machine: two sessions on the one remote-access connection (`RemoteSource`). Rig: `wsl.exe -u root` into the
  game's own `/run` through `/proc/<pid>/root` (`RigSource`); the numbers' loop finds the game on the slot, and the
  record stream restarts when the game does. `run_game.sh` preloads `pad-rec.so` when `PAD_REC=1`, a mode
  `.so` is loaded, or the card carries the recorder (`PAD_REC=0` turns it off).
- Clocks: recorder ms and mode-log ms are each mapped to this computer's clock by the smallest seen offset.

## Proof (2026-12-02, rig 3, Godzilla LE 1.16, hidden and muted)

- 8 `swpoke` presses (Maser Target, Pop Bumper, the four lanes, Shooter Lane, Right Slingshot) each showed on
  the feed by name in 0.085-0.137 s (limit 0.5 s). Closed = level 0, as expected.
- Cost, interleaved 3x20 s: the game used 35.8 % of a core unwatched, 35.3 % watched (noise); the feed's own
  processes at most 16 ticks in 20 s on the rig host.
- Closing stops both streams in 0.2 s; leaving the Network tab closes the page.

## Left for later

- The real machine is not proven (not owed): `mkfifo` on the card (the script falls back to `mknod`) and the
  numbers on its BusyBox shell.
- Lamps are shown as the board output frames the game sends ("Lights and motors"), not per lamp.
