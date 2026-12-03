# Check this machine (PAD-1793)

David (2026-12-01): "be able to diagnose effortlessly if there is an issue with any custom software mod or
otherwise". Check this machine reads what the machine already keeps (the flight recorder's games, PAD-1787; the
crash records and hangs, PAD-1788; the health numbers, PAD-1789) and says in plain words what most likely went
wrong, worst first, and whose it is: PAD's software, the game, or the machine itself. Each finding shows what was
seen, what it most likely means and the games and moments that show it. Nothing on the machine is changed.

## Where it is

- Network tab, Machine health card: **Check this machine** and **Check a logs zip…**.
- Machine care, Game history: **Check these games** (only what this computer collected, no connection).
- My machines, a machine's remote access panel: **Check this machine**.
- The sheet's picker also checks a game on an emulator rig (its `/dump`, read over `\\wsl.localhost`).

Checking the machine first collects its new games (core/machine_history.collect), then reads its crash records,
hangs and health numbers (one tar) and the logs report (card space, Wi-Fi). If the machine can't be reached, the
games this computer collected are checked and the sheet says so.

## The rules (core/machine_check.py)

Each rule is a small function over an `Evidence` (games, crash texts, hangs, health lines, report) and has its own
test on recorded games with one fault planted (tests/test_machine_check.py). Names come from the title's
switch_list.txt (the emulator's tables, read from the image). With no names, switches are named by board and bit
and the ball-eject rule is skipped; the sheet says so under "Not checked".

| Rule | Whose | What it looks for |
| --- | --- | --- |
| crash-ours / crash-game / crash-sent | ours / game / game | crash marks and crash-N.txt: whose code it was in (pad-rec's own words), the mode running; a signal sent from outside is a note |
| hang-ours / hang | ours / game | hangs.log: stuck in PAD's mode library, or elsewhere |
| only-with-mode | ours | a crash, hang or board faults in 2+ games with a mode and in none of 2+ games without it |
| mode-slow | ours | a call over 16 ms in 2+ samples, one over 50 ms, or over budget in 5%+ of calls (on an emulator rig: one of 0.5 s+) |
| mode-memory | ours | heap growing 4 MB+ while a mode runs |
| refused | ours (note) | a mode refused in 3+ games and never started |
| board-faults | machine | a node board not answering, shorts, checksum errors (serious from 2 games or 10 dropouts) |
| switch-dead | machine | a switch used in 3+ earlier games (80%+), silent in the last 3 games of 60 s+ |
| switch-stuck | machine | the same, but closed the whole time |
| switch-chatter | machine | 3+ bursts of 4+ edges under 5 ms apart (spinners exempt) |
| eject | machine | in a game, with the shooter lane empty, the ball trough coil fired and the lane switch never followed within 4 s, twice |
| heat / card-full / wifi | machine | 85 °C+ (95 °C serious), card under 3% or 20 MB free (or the recorder paused), Wi-Fi under -75 dBm or dropping |

Tech alerts are not marked by the runtime yet, so there is no tech-alert rule. The ball trough coil is found by a name
that starts with "trough" (every Spike 2 title calls it just TROUGH; Guardians' GROOT-TROUGH EJECT is not it).
Per-title extras go in `FOLLOW_TABLE`. Recordings where the runtime ran but marked no game start are attract or boot:
they are not counted as games and not judged for switches.

## Games with and without PAD's modes

Each game is marked by the mods it ran: "(with kaiju_rush)", or "(PAD's modes off)" for a game the mode runtime
did not run. The summary line counts both, and only-with-mode compares them.

**Play one game with PAD's modes off** (Machine care's Restart row, and the check sheet) leaves
`/dump/pad_stock_once` on the card and restarts the game. The mode runtime's constructor deletes the file first and
then hooks nothing, so that run is the stock game; the flight recorder (its own preload) still records it. The modes
are back at the next restart. A card whose mode library predates this ignores the file: the app sees the file still
there after the restart, removes it and says to write the card again. The prebuilt mode.so and mode64.so are rebuilt.

## Proof

`scripts/proof_pad1793.sh` plays Godzilla LE 1.16 on an emulator rig with PAD's modes and the flight recorder on,
then runs the check over what was recorded (PAD-1793, 2026-12-02):

| Set | Planted | Found |
|---|---|---|
| mode | the crash_test mode: an 8 s hang in its tick, then a null write | crash-ours (crash_test), hang-ours, mode-slow: all "PAD's software" |
| board | node 12 answers, then is unplugged at 300 s (`PAD_NB_UNPLUG=12@300`) | board, the machine's, serious: 3 games, no answer from 298.8 s |
| eject | ballfeed off: the trough fires and no ball comes | eject, the machine's: 17 fires, no ball within 4 s |
| switches | Right Return Lane held closed and Left Outlane never pressed from game 4 | switch-dead "Left Outlane stopped working" and switch-stuck "Right Return Lane seems stuck closed", both the machine's |
| stock once | `/dump/pad_stock_once` left on the card | the flag was taken, the run was the stock game (no marks), the recorder kept its switches |

Library sweep: one clean game on each of 48 Spike 2 builds (`sweep`, rigbatch, 2 rigs). The check found nothing on
any of them except Led Zeppelin LE and Pro 1.22: a real crash (SIGBUS) in the game's own code on the rig, with no
PAD mode running, so "crash-game" is right. The sweep found five false alarms first, now fixed and tested: one 18 ms
call called a slow mode, attract recordings counted as games, short slow calls on a busy emulator, the trough rule
matching no title (and Groot's trough), and trough pulses at power-on or with a ball already in the lane.
