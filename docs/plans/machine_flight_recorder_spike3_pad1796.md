# PAD-1796: the flight recorder, crash records and health numbers on Spike 3

Part 2 of the machine-troubleshooting set. It carries PAD-1787's recorder
(`machine_flight_recorder_pad1787.md`) over to Spike 3, then to JJP. The other
platforms come in a later landing of this ticket.

## What changed

- **One source, two builds.** `pad-rec.c` builds as `pad-rec.so` (Spike 2, 32-bit ARM) and
  `pad-rec64.so` (Spike 3, aarch64). `build_rec.sh all` builds both and runs `t_rec.c` on each under
  qemu.
- **What it hears on Spike 3:**
  - The bridge, `/dev/ttyAMA5`. Frames are `02 cmd id payload sum 03`, with escape byte 1b. A
    cmd 0x41 frame carries one masked node exchange, and the recorder unmasks it the way
    `s3bridge.py` does. A reply status of 04 is a timeout.
  - The CPU board's SPI chain, `/dev/spidev4.0`: the service buttons, the coin door opto and the
    headphone and volume inputs. The 8 bytes read back are active low, and a change becomes switch
    edges on node 0x40, "cabinet buttons". SPI bit i is the game's table entry node 0, index i+8.
  - Frames the bridge itself answers are recorded as node 0xff, "bridge".
- **Where it is installed.** It goes on the card next to the modes, as `/games/pad/padmode/pad-rec.so`
  (`spike3_modes.files()`). The hook puts it first in the game's `LD_PRELOAD`, ahead of the mode
  library.
- **Crash records, health numbers and marks.** These now work in the 64-bit mode runtime as well
  (`pad_mode_runtime.c`, `mode64.so`):
  - The crash feed.
  - The health section. A frame is timed at `drmModePageFlip`, since Spike 3 has no `eglSwapBuffers`
    to time.
  - The ball, game, tilt and mode marks.
- **The app side.** `flight_record.py` names node 0x40 and 0xff and reads SPI bits through the table
  offset. `machine_care.py` flushes the Spike 3 recorder before it copies the record, and its
  report lists `/games/pad/padmode` and `/tmp/game_restarts`.

## Crash handling fixed along the way (both platforms)

- **Arming order.** On Spike 3 the mode library's constructor runs before the recorder's. The feed
  arrived first and its log said "crash records: off". Now the recorder arms once, from whichever
  runs first.
- **A game that stops itself.** A SIGABRT the game sent to itself (abort, a failed check) used to read
  "sent by another program". Now it reads "the game stopped itself on purpose".
- **Our handler, put back faster.** The game installs its own crash handlers as it starts. For the
  first 30 s the watchdog now puts ours back every 250 ms (every 2 s after that), so a crash in
  those first seconds still gets a record.
- **A game that lives through a signal.** Star Wars ELG's own SIGSEGV handler logs a SIGSEGV sent
  from outside and plays on. The recorder used to leave the run marked "crashed" with records off.
  Now it calls the game's handler itself. If that handler returns, the record adds "afterwards: the
  game's own handler returned and the game went on", the run is "running" again, and the next
  crash is recorded too.

A qemu note for rig proofs: qemu-user 8.2 never passes an outside SIGABRT on to the program, so
neither our handler nor the game's runs. Use SIGSEGV for an outside test crash on the rig. A real
machine delivers both.

## Proof

### Under qemu (`c:\tmp\pad1796\sigrepro`, a stand-in "game" with the recorder preloaded)

| case | record |
| --- | --- |
| outside SIGSEGV, no game handler | crash-00, "sent by another program"; the game dies |
| outside SIGSEGV, the game's handler re-raises | crash-00; the game dies |
| the game's own abort(), with or without its own handler | crash-00, "the game stopped itself on purpose"; dies |
| two outside SIGSEGV, the game's handler returns | crash-00 and crash-01, each "went on"; run state "running" |
| outside SIGABRT | none: qemu does not deliver it (see above) |

### Rig proof 2: Star Wars ELG 1.10, slot 7, 843 s of game

The recorder was preloaded first. One game was played (one Start, one plunge), then the game got an
outside SIGSEGV at 123 s.

- **The crash.** It was recorded: `crash-00.txt`, counts "crashes 1", and the mode log said
  "crash: SIGSEGV in a system library". The start line read "game start 1, the first start
  recorded". The wrong "off" line is gone.
- **The bridge census against the rig's own tally.** The recorder's census (frames for each node and
  command, written every 60 s) was compared with `s3bridge.py`'s 30 s tally of the same frames:
  - Commands seen only at start-up match exactly: 8/72 142 = 142, and each node's fe 50 = 50.
  - Steady streams fall short by the same 26 s of their own rate. That is the part after the last
    census, at 843.6 s; the bridge tallied to 870 s. Examples: bridge 0x25 72050 / 74161, node 8 cmd
    85 5274 / 5442, node 8 ff 1679 / 1729.
  - Where the recorder has more (node 8 cmd 8a 394 / 360, and the rare commands), the bridge's tally
    is the one missing frames: it prints only the top 24 streams in each window.
- **Losses.** 140 bytes were lost out of 1.37 MB (the copy found the ring busy), and 0 records
  were dropped. There were no bad bridge frames.
- **Switches against play.sh's actions:**
  - START BUTTON (8/35): 4 edges, two presses (the held GAME SETUP press, then Start).
  - SHOOTER LANE OPTO (8/28): 2 edges, the single plunge.
  - TROUGH 6 (8/40): 2 edges.
  - TROUGH 1 (8/45): 1 edge.
  - The marks "ball start 1" and "game start 1" came at 36.3 s, then "crash 11" at 123.5 s.
- **Cost.** The game thread's copying took 0.66 s and the recorder thread 2.83 s, over 843 s of game.
  It wrote 42 KB in 14 writes.

### Rig proof 3: the SPI chain

Star Wars ELG 1.10 again, 461 s of game, this time with the crash fix in place. After the game, SERVICE
MINUS was pressed 5 times on the SPI chain (`s3press.py sw`, 300 ms each, 1 s apart). Then the game got
an outside SIGSEGV.

- **The SPI presses.** The record has exactly 10 edges on cabinet buttons bit 2 (the game's table
  entry 0/10, SERVICE MINUS), 5 presses down and up, each held 0.27-0.31 s. There are no other
  cabinet-button edges. The first state seen was all at rest.
- **The crash.** It was recorded (crash-00). The record ends "afterwards: the game's own handler
  returned and the game went on". The run state is "running", and the mode log says "the game
  lived through the SIGSEGV and went on; still recording".
- **Losses.** 167 bytes were lost out of 653 KB, and 0 records were dropped.

## JJP (landing 2)

JJP has no read() to tap: the game is wrapped in Sentinel and resolves libc itself, so a hook never sees the I/O
boards. The mode runtime (`jjpmodes.so`) already polls the game's own objects every 2 ms for the input trace
(PAD-1805). The health counts ride that same thread (`tools/jjp_emu/jjp_health.c`, included from `jjp_trace.c`).

- **Switches.** Each switch's on and off edges, and the time of the last one.
- **Coils.** Each object in `coil_table` (state at +0x28: 0 off, 3 a pulse, 2 or 4 a held, duty-cycled coil). A
  change from off counts one fire, as a pulse or a hold. Stepper motors are skipped: their phases change faster
  than a 2 ms poll can count.
- **Games and balls** come from the trace's own game and ball tracking, so they count with the trace off too
  (`input_trace = off` only stops the trace file).
- **`/jjpe/temp/pad_health.log`** is rewritten every 60 s and at each game's end: one `[health]` line (up time,
  games, balls, switch edges, coil fires, starts, crashes, cpu, max rss), then `[sw]` and `[coil]` lines.
- **`/jjpe/temp/pad_crash.log`** gets a `[start]` line each time the game starts, and a `[crash]` block when it
  is hit by a fatal signal: who sent it (the game itself, another program, or a fault with its address and the
  library it was in), the game state, game and ball, and the last 16 switch edges. If the game's own handler
  returns and the game goes on, an `afterwards:` line says so. The file moves to `.1` past 256 KB.
- **The game installs its own crash handler** after ours when no modes run. Every 2 s the trace thread checks and
  puts ours back in front (it still chains to the game's).
- Grab logs already takes `/jjpe/temp/*.log*` (`machine_care.JJP_LOG_LIST`), so both files reach the app as they
  are.

### Rig proof: Wonka 03.03, no modes, hidden and muted (`c:\tmp\pad1796\jjp`)

One game of three balls, seven presses of the TV target, then a SIGSEGV sent to the game. A poller saved the
rig's I/O board rise counters (jjpcuse `out_rise`) at each health rewrite.

- **Pulse coils match the board exactly:** kickback 2, the three pop bumpers 2 each, both slingshots 2, the
  topper 2, the Start button light 154 (152 pulses and 2 holds).
- **Held coils read higher on the board.** The board counts every on-step of a duty-cycled hold, while the
  health count counts one fire per hold (trough VUK: 7 holds, 117 rises). That is by design.
- **Switches:** the TV standup reads on 7, off 7.
- **Totals:** up 194 s, 1 game, 3 balls, 61 switch edges, 197 coil fires.
- **Crash:** `SIGSEGV, up 194 s, sent by another program, pid …, game state 4, no game, game 1 of this run,
  ball 3`, with the last 16 edges, and the guard's "our crash handler is back in front" line before it.

## Left for later

- Spike 1, Spooky, American Pinball and the others: notes only, built only where a mode or mod of
  ours runs.
