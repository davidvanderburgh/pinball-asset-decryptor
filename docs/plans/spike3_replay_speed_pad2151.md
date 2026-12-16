# Spike 3 replay: speed, jump and a true pause (PAD-2151)

Replaying a machine's recorded game on the Spike 3 rig (PAD-1804) had one speed and no jump; Spike 2 replays have
both (swreplay.py over hwshim's PAD-484 game speed). This brings the same controls to Spike 3: 0.5x / 1x / 2x / 4x in
the Emulate tab's replay card, Jump to a point of the game, and Pause / Resume.

## How

| Piece | What it does |
| --- | --- |
| `tools/spike3_emu/s3speed.c` -> `s3speed.so` | Preloaded into the game (aarch64, under qemu-user). Runs every clock the game reads (clock_gettime, gettimeofday, time, the futex/clock syscalls) and every way it waits (cond_timedwait, nanosleep/usleep/sleep, clock_nanosleep, select/pselect/poll/ppoll, futex waits, POSIX timers) K times the wall's. hwshim.c's warp, ported: game = real - paused + off(P), off re-based on every change of speed, so the game's clock never jumps. |
| the control block | 16 bytes in the slot (`<slot>/speed`, bound at `/run/padspeed`, `PAD_S3_SPEED`): magic "S3SP", speed asked x1000, speed in effect x1000 (the game's answer), ms held frozen. `s3speed.py` reads and writes it (`s3speed.py SLOT [K]`). |
| HOLD (asked = 1) | The game's clock stands still while the game runs on: waits come back in 50 ms slices and look again, the POSIX timers are disarmed with the game time they had left and armed again on the release. This is the replay's Pause. |
| `s3replay.py` | The feeder's clock integrates real time x the speed in effect (GameClock), so switch changes go in on the game's clock at any speed. `speed K` asks the block; `pause` holds, `resume` lets go at the speed it had; `jump MS` runs at 4x to the record's MS and back to the speed it had (a jump back is refused: the game cannot be unplayed). It always asks for its starting speed at go, 1x too (see below). |
| `s3run.sh` / `s3build.sh` / `s3launch.sh` | Build and preload s3speed.so with the other guest preloads; a rig built before it has one speed and the old freeze (the feeder says so and refuses speed and jump). |
| web UI | `emulate_replay.py` no longer refuses speed and jump for Spike 3; the card shows the speed row and Jump as on Spike 2. Spooky (VPX-side replay) keeps its fixed speed. |

## Why pause is a hold, not a SIGSTOP

The first pause on the rig ended the game (exit 5, `GAME EXIT DISPATCH TIMEOUT by watchdog`), and so did the OLD
pause (a plain SIGSTOP / SIGCONT of 20 s, the control run): Star Wars' main thread (0x315cb0 in the 1.10 game) takes
CLOCK_MONOTONIC, adds 10 s and waits on the dispatch's condition variable; ETIMEDOUT is the dispatch timeout. Its
dispatch is ticked by a 60 Hz SIGEV_THREAD timer (16.67 ms, created at 0x1b495c).

- A SIGSTOP stops the game but not the kernel's clocks: the 10 s deadline passes while it is stopped, and the wait
  times out the moment it runs again. Telling the game's clock about the stop afterwards (the paused ms) did not
  save it either.
- Holding the clock in s3speed.so did, once the warp is on before the pause: a wait the game began while the warp
  was still off (no speed ever asked) went straight to the kernel with a real deadline, and ran out 10 s into the
  hold. So the warp is on from the first request, 1x included, and the feeder always makes one at go. A plain
  emulator run (no feeder) never asks and runs exactly as before.

`PAD_S3_SPEED_LOG=1` (passed by s3run.sh) logs what a game times with to game.err: first use of each clock and raw
syscall, its timers, waits of a second or more, each change of speed, the timers a hold puts by, and the game's exit
code with its call site. That log found the above.

## Proof (rig 2, hidden, muted; Star Wars ELG 1.10 with the PAD-1845 machine recording, 3 min 26 s, 182,030)

| Run | Result |
| --- | --- |
| 2x all through | Game took 2x (block: "2x, asked 2x"). On the game's clock the ball ends fall where 1x puts them (122780 / 190635 / 258543 ms vs 122490 / 190413 / 258260). Ball 1 39,510, ball 3 172,530, game over 182,030 as the machine; ball 2 98,390 vs 98,520. |
| 1x, pause 20 s at 60 s, resume, jump to 160 s (4x), back to 1x, then 4x to the end | Game alive to its game over and back in attract; 94 of 94 switch changes in, the latest 62 ms after its time; the game's clock left the 20 s out (game over at 263381 ms of game time, vs 263672 in the 2x run). |
| control: the old freeze (SIGSTOP 20 s) | Game gone with exit 5 on the CONT: the pause was already fatal before this ticket. |

At 2x and 4x the game draws fewer frames per second of its own time, so a pick made by frame (the start film's
random clip, some scoring timed by frames) can part from the machine; the replay's check says where it parted. For a
replay that must match the machine move for move, play it at 1x; the speeds and jump are for getting to the part
worth watching.

## Titles

The shim works below the game (libc and the kernel's interface), and the dispatch watchdog is the Spike 3
framework's, so it applies to every Spike 3 title. Proven per title by booting it with the shim, holding 20 s and
running 2x 20 s on rig 1/2, hidden and muted: every title's newest build took the hold (its 60 Hz timer put by and
armed again), ran at 2x and was still running at the run's 260 s cap, no dispatch timeout.

| Title (newest build) | Hold 20 s | 2x | Alive after |
| --- | --- | --- | --- |
| Star Wars ELG 1.10 | yes (full machine replay, above) | yes | yes |
| AC/DC Remastered 0.87 | yes | yes | yes |
| Fallout LE 0.82 | yes | yes | yes |
| Pokemon LE 0.88 | yes | yes | yes |
| Pokemon Pro 0.88 | yes | yes | yes |
| Star Wars 2025 LE 0.96 | yes | yes | yes |
| Star Wars 2025 Pro 0.84 | yes | yes | yes |
| Transformers LE 0.96 | yes | yes | yes |
| Walking Dead Remastered LE 0.92 | yes | yes | yes |
