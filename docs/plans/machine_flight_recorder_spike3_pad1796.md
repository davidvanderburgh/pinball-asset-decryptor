# PAD-1796: the flight recorder, crash records and health numbers on Spike 3

Part 2 of the machine-troubleshooting set. It carries PAD-1787's recorder
(`machine_flight_recorder_pad1787.md`) over to Spike 3, then to JJP. The other
platforms are planned at the end, one landing each.

## What changed

- **One source, two builds.** `pad-rec.c` builds as `pad-rec.so` (Spike 2, 32-bit ARM) and
  `pad-rec64.so` (Spike 3, aarch64). `build_rec.sh all` builds both and runs `t_rec.c` on each under
  qemu.
- **The game history (PAD-1790) on both.** The recorder keeps one file a game in `/dump/pad_history` on
  Spike 3 too. Its own file calls use the aarch64 numbers there (`openat`, `renameat`, `unlinkat`,
  `faccessat`, `statfs`), and `t_rec.c` runs the history tests on both builds.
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

## The other platforms (notes, landing 3)

A recorder can only live where code of ours already runs on the machine. Where it does, the counts ride that
code's own tick, as on JJP, and the files go next to the log it already keeps, so Grab logs needs no new path.
None of these has a crash handler or a flight recorder today. Each is one landing, with its own rig proof.

- **Spike 1: done (landing 6, below).**
- **Spooky, Unity titles: done (landing 5, below).**
- **Spooky, Looney Tunes: done (landing 11, below).**
- **Spooky, Rick and Morty and Alice Cooper: done (landing 10, below).**
- **Spooky, pinHeck DMD games** (`pinheck/padheck.c`, PIC32, 1 ms tick). There is no file system to write to:
  only the UART monitor. Counts could go there as a `[health]` line once a minute. That is useful only with a
  serial cable attached, so it is low value. Leave it unless asked.
- **American Pinball: done (landing 7, below).**
- **Dutch Pinball: done (landing 8, below).**
- **Chicago Gaming: done (landing 9, below).**
- **Barrels of Fun: done (landing 3, below).**
- **Pinball Brothers: done (landing 4, below).**
- **Williams, Capcom and the other ROM machines.** No code of ours runs on them, so there is nothing to build.

Order by value: Spike 1, American Pinball and Dutch Pinball, then Chicago Gaming. pinHeck goes last.

## Barrels of Fun (landing 3)

PAD's code on a Barrels of Fun machine is the video-mode runtime (`tools/padvm/padvm_fast.so`). The multi-boot hook
preloads it into the game whenever a video mode is installed. It already sees every line between the game and its
FAST Neuron. The new `tools/padvm/padvm_health.h` reads those lines before the runtime changes any of them, and
whether or not a video mode is set up.

- **Switches.** `-L:<n>` is active and `/L:<n>` inactive; an edge is a change of level. Each switch's level before
  its first line comes from the `SA:` reply, turned over where the game's `SL:<n>,2` reverses it. Only the port that
  answered `SA:` counts, because a BICS board's `-L:0` is its own index, not switch 0.
- **Drivers**, read the way `tools/bof_emu/bofvpx.py` reads them:
  - `TL:<d>,1` is a pulse.
  - `TL:<d>,3` is a hold, counted when the driver was not already on.
  - `TL:<d>,0` arms the driver's rule and `TL:<d>,2` turns the driver off.
  - `DL:` sets the rule's switch. The rule is live unless its trigger has bit 0x80.
  - The board fires a live rule itself when its switch goes active. The runtime counts that as a rule fire.
- **Files** go in the runtime's folder (`padselect/vm` on the machine), next to `padvm.log`:
  - `pad_health.log` is rewritten every 60 s.
  - `pad_crash.log` gets `[start]` and `[crash]` records, in the same format as JJP's.
- **Crash handler.** A thread of its own checks every 2 s that our crash handler is still in front, and chains to
  the game's.
- **No games or balls.** The runtime does not know the title's trough, so it doesn't count them.
- **Not yet in Grab logs.** It knows only Stern and JJP machines, so these files are read off the machine by hand
  for now.

### Rig proof: Dune, no video mode installed, hidden and muted, PAD-Runtime slot 6 (`c:\tmp\pad1796\bof`)

A bofhw plugin (`boardcount.py`) counted what the emulated board sent and was sent: switch level changes, `TL:`
pulses and holds, and rule fires on live rules. The run took 122 s: 2 coins, Start, plunge, then 5 taps each on the
thumper bumper and both slingshots, then a SIGSEGV sent to the game.

- **All 20 drivers equal the board's counts** (pulses, holds and rule fires). That includes driver 3 (the Start
  button light): 124 holds. The three rule drivers (10, 13, 23) have 5 rule fires each, one per tap.
- **All 8 switches equal the board's counts,** on and off.
- **Crash record:** `SIGSEGV, up 122 s, sent by another program, pid …`, with the last 16 switch edges. The game
  then died.

## Pinball Brothers (landing 4)

PAD's code on a Pinball Brothers machine is the video-mode runtime (`tools/padvm/padvm_pbio.so`), preloaded into
pinprog (the rules) and vidprog (the screens) when a video mode is installed. Only pinprog counts: it is the one that
talks to the I/O boards. It uses the same `tools/padvm/padvm_health.h` as Barrels of Fun, with a second reader for
the frames of Pinball Brothers' own I/O board (Alien, ABBA, Queen). The game's first write to the board's port says
which reader to use: a frame header (0xA0 to 0xBF) means Pinball Brothers' own board, anything else FAST (Predator).
So it counts whether or not a video mode is set up.

- **Switches.** `0x54 0x31 <sw> <1|0>` is a change. A switch's level before its first change comes from the game's
  read-switch requests (`0x53 <sw>`), answered in order (`0x53 0x33 <1|0>`).
- **Coils**, read the way the rig's board (`tools/pbio_emu/pbioboard.py`) counts them:
  - `0x4E` with mode 7 or `0x4A` is a hold. Each request counts, as the board counts it.
  - `0x4E` with any other mode but 0 is a pulse. Mode 0 only sets the coil up.
  - `0x57 <sw> <coil> <coil>` is a rule. The board fires the rule's coils itself when the switch is made; that counts
    as a rule fire.
- **Predator** (FAST, `pbio_fast.h`) reads its board's lines through `fgets`. Those lines go to the FAST reader.
- **Files** go in the runtime's folder (`/mnt/log/vm` on the machine), next to `padvm.log`, in the same format as
  Barrels of Fun's.

### Rig proof: Alien 4.12, no video mode installed, hidden and muted, PAD-Runtime slot 6 (`c:\tmp\pad1796\pb`)

The board's own counts are its `coils.fired` (every pulse, hold and rule fire) and the switch changes in its
`board.log`. The run took 130 s: 5 coins, Start, Launch, then 5 rounds of taps on both slings, the three jets and both
flipper buttons, then a SIGSEGV sent to pinprog.

- **All 18 coils equal the board's counts.** That includes the trough eject (coil 1), the launcher (coil 0, 5
  pulses), the flipper buttons' rules (coils 5 and 16, `[coil] 10` in hex, 10 rule fires each from 5 presses, as the board counts
  them) and a hold (coil 25, `[coil] 19`).
- **All 16 switches equal the board's counts,** on and off. That includes trough 6 going off when the ball was
  served: its level before came from the game's read-switch requests.
- **Crash record:** `SIGSEGV, up 130 s, sent by another program, pid …`, with the last 16 switch edges. pinprog then
  died.

## Spooky Unity titles (landing 5)

PAD's code on a Spooky Unity machine (Scooby-Doo, Beetlejuice, Texas Chainsaw, Evil Dead, Halloween, Ultraman) is
the mode loader `padunity.so`, preloaded into the game's player when modes are installed. It now counts in C, with
the same `tools/padvm/padvm_health.h` as Barrels of Fun and Pinball Brothers, and a third reader for Spooky's two
boards. The C# side is untouched.

- **Which bytes.** The game talks to its board through Mono's serial port. `padgate.c` already sits on `write` and
  Mono's `write_serial`; it now also sits on `read` and Mono's `read_serial`. The board's port is the terminal the
  game's first board message (0x3E or 0x3C) goes to. Inside our own `write_serial`/`read_serial` the libc call
  under it is not counted again. What is counted going out is what really reached the board: after the video-mode
  gate dropped its coil messages, plus the gate's kick.
- **Which board.** The game's first byte says: 0x3E a Warden, 0x3C a Pinotaur.
- **Coils and rules** are read the way the rig's boards (`spkwarden.py`, `spkpinotaur.py`) count them: a power
  message on a coil already held fires nothing; a slingshot's or pop's auto-action and a flipper button fire their
  coil when the switch is made, counted as rule fires.
- **Crashes.** Mono itself uses SIGSEGV and SIGFPE: a null reference or a division by zero in the game's C# code
  faults, and Mono's handler turns it into an exception and returns. A fault Mono's handler returns from is no
  crash, so its record is taken back out. A signal sent by another program always stays.
- **Files** go in `/game/logs/`, next to `padunity.log`.

Along the way the crash record's "afterwards" line lost its claim that the game went on: Unity's handler returns
too, then the game dies. It now says only that the game's own handler returned (here, in JJP's and in the other
runtimes).

### Rig proof: Scooby-Doo 2025.12.01.09, hidden and muted, slot 1 (`c:\tmp\pad1796\spk`)

The board's own counts are its `coils.fired` (every pulse, hold, auto-action and flipper fire) and the switch
changes in its `warden.log`. Coin, Start, plunge, then 5 rounds of taps on the three slings, the left spinner and
both flipper buttons, then a SIGSEGV sent to the player after 145 s.

- **All 9 coils equal the board's counts** (36 fires): the slings' and flipper buttons' rule fires (5 each), and the
  holds (coils 10, 23, 24 and 27).
- **All 14 switches equal the board's counts,** on and off, including the trough and shooter lane as the ball was
  served and the flippers' end-of-stroke switches the board closes itself.
- **Crash record:** `SIGSEGV, up 145 s, sent by another program, pid …`, with the last 16 switch edges. Unity's
  handler logged "Caught fatal signal", handed back, and the player died.

## Spike 1 (landing 6)

PAD's code on a Spike 1 machine is the video mode linked into the game program itself (`tools/padvm/s1/padvm_s1.c`,
grown in by `s1grow.py`), so it runs only on a card with a video mode. The counts are in a new
`tools/padvm/s1/s1_health.h`. Like the rest of that code it is freestanding: every outside call is one the game
program already has, linked by name. The game has no `strftime` or `getrusage`, so the time stamp is built by hand,
CPU time comes from the process clock and peak memory from `/proc/self/status`. All seven Spike 1 cards in the
library have every call it needs.

- **Switches.** The node-board switch bytes `sys_node_board_device_switch_update_inputs` hands on, before the play's
  buttons are hidden from the game: what the switches really did. A switch is `node * 64 + index`, the switch
  map's "node,index".
- **Coils.** A new hook on `NODEBUS_TransferMessage`, every request to the node boards. Command 0x40 with its whole
  setting is a pulse, or a hold when it has a hold power and no end. 0x40 with only the coil fires it on the setting
  it was given. This is how the rig's own `nodebus.py` reads the wire. A coil is `(node << 8) | index` in hex.
  The node boards' own flipper and sling fires never cross the wire, so they are not counted.
- **Crashes.** A SIGSEGV, SIGBUS, SIGILL, SIGFPE or SIGABRT handler that writes the record and then chains to the
  game's own, put back in front of the game's every 2 s. With no game handler the default ends the game as before.
- **Time.** All of it rides the display thread's every frame. The file is written every 60 s.
- **Files** go next to `padvm/padvm.log`: `padvm/pad_health.log` and `padvm/pad_crash.log`.

Tests: `tests/padvm_s1_health_harness.c` runs the header under Linux libc with the clock in hand (switch edges, the
coil shapes, the file, the handler put back, chained and a real SIGSEGV), in `tests/test_padvm_health.py`.

### Rig proof: Game of Thrones LE 1.37 with Night Harbour, hidden and muted (`c:\tmp\pad1796\s1out\rig`)

The rig's node-bus log (`S1_NB_LOG`) is its own record of every switch read and coil request. Coin, Start, then 5
rounds of taps on 8 switches, then a SIGSEGV sent to the game after 142 s. `s1compare.py` holds the health file
against the log, cut at the game's reboot after the crash.

- **All 54 coils equal the wire** (196 pulses and holds) and **all 12 switches equal the wire** (93 edges), on and
  off; each tapped switch reads 5 on, 5 off. 0 differences.
- **Crash record:** `SIGSEGV, up 142 s, sent by another program`, with the last 16 switch edges. Game of Thrones
  has no SIGSEGV handler of its own, so the game died and the rig's loop started it again; its first line then read
  "crash records on (1 from before)".

## American Pinball (landing 7)

The game is SkeletonGame on procgame, in its own Python. `padvm_proc.py` (put in the game by the video mode's
loader on the machine, or run by the preloaded `padvm_py.so` on the rig) now starts the health counts before it
looks for a video mode. The counts and files are `padvm_health.h`'s, in `padvm_py.so`, reached through ctypes;
on the machine the build copies `padvm_py.so` next to `padvm_proc.py` in `pad/vm`.

- **Switches.** Each switch event procgame hands the game (`GameController.process_event`, closed or open,
  debounced or not).
- **Coils.** Each Driver call that fires one of the game's coils (`game.coils`; lamps are drivers too and are not
  counted). `pulse` and `future_pulse` are a pulse, or held when 0 ms is asked for. `patter` is held.
  `pulsed_patter` is a pulse, or held with no run time. `schedule` (and `enable`) is held with no end and a pulse
  otherwise; an empty schedule turns the coil off and is not counted. The board's own rules (flippers,
  slingshots) fire with no call from the game, so they are not counted.
- **Crashes.** The signal handler is the shared one. A Python error nothing in the game caught has no signal, so
  `sys.excepthook` writes a `[crash]` block naming the error and the file, line and function, then hands on to
  the game's own hook.
- **Files:** `pad/vm/pad_health.log` and `pad/vm/pad_crash.log`, next to `padvm.log`.

### Proof (Houdini 21.10.25, hidden and muted, slot 6)

The rig's other instrument is the fake P-ROC's own wire log (`AP_WIRE_LOG`, in `tools/ap_emu/py/aprun.py`): every
driver call it takes and every switch event it hands the game. Coined, started, tapped 8 switches 3 times, waited
past the 60 s file, then sent SIGSEGV.

- **All 9 coils that fired equal the wire** (213 pulses and holds), and **all 14 switches equal the wire** (72
  edges), on and off. 0 differences. The game has 36 coils.
- **Crash record:** `SIGSEGV, up 131 s, sent by another program`, with the last 16 switch edges. The game's own
  SIGSEGV handler (pygame's) then hung the game until the rig stopped it. That handler is the game's and runs
  the same without us.

## Dutch Pinball (landing 8)

The Big Lebowski's `dp` framework is procgame's own copy under other names: it has no `procgame` module.
`padvm_proc.py`'s Health takes `dp.main.Main.process_event` for switches and `dp.driver.Driver` for coils, with the
game's coils on `Main.instance`. It counts in the rules' process only (the screen is a forked child). The same
`padvm_py.so` the machine already preloads keeps the counts; the files go in the video mode's folder, next to
`padvm.log`. This runs only where a video mode of ours is installed.

- **Once per call.** dp's `patter` goes through `schedule`, so a Driver call made from inside another is not
  counted again (the first proof run had held coils at double the board's count).
- **The library by its path.** The frozen game's ctypes would not open the preloaded library by `None`, so Health
  also opens it by the path the process mapped it from (`/proc/self/maps`).

### Proof (The Big Lebowski 1.15, hidden and muted, slot 6)

The rig's other instrument: a proof-only block in the rig's copy of `padvm_proc.py` logs every driver call dp's
FakePinPROC takes, and every switch event its keyboard layer hands the game (where the rig's presses come in).
Coined, started, tapped switches, waited past the 60 s file, then sent SIGSEGV to the rules' process.

- **All 28 coils that fired equal the board** (145 pulses and holds), and **all 8 switches equal it** (37 edges),
  on and off. 0 differences. The game has 64 coils.
- **Crash record:** `SIGSEGV, up 120 s, sent by another program`, with the last 16 switch edges; the game ended.

## Chicago Gaming (landing 9)

`vm_cgc_runtime.h` is preloaded into the game program only where a video mode of ours is installed. It starts
Health as soon as it knows the program, before the video mode loads, so a crash during load is recorded too. The
files go in the game folder (`/home/debian/emumm` or `/home/debian/pin`), not `/tmp`, so they survive the reboot
after a crash. A 1 ms thread reads 80 switches and the 32 WPC solenoids.

- **Switch numbers are WPC's.** Matrix 11..88, coin door D1..D8 as 1..8, flipper buttons F1..F8 as 91..98.
  Coils are WPC solenoid numbers.
- **Both engines.** On emumm (Medieval Madness, Attack from Mars, Monster Bash), switches come from
  `emu_getPF_Sw` / `emu_getSys_Sw` and coils from `wms_sol_get`, or from the WPC state block where that name is
  stripped. On pin (Cactus Canyon), they come through the program's own WPC-to-board maps. A trough opto is
  counted the way the game reads it: a ball on it is "on".
- **What counts as a coil firing.** A coil firing is it coming on after at least 50 ms off. On for over 250 ms
  makes it a hold. Switches settle for the first 10 s: the start-up levels are the rest state, not edges.
- **Faults the game recovers from are not crashes.** If a handler fixes a fault and returns, the run carries on.
  Cactus Canyon's unaligned stores at each ball start are fixed so (by the machine's kernel; on the rig, by the
  rig). A signal another program sends is still recorded.

### Proof (Medieval Madness and Cactus Canyon, hidden and muted, slot 6)

The rig's other instrument: the rig's shim logs every coil change and every switch level it writes. Coined,
started, tapped 14 switches and both flipper buttons three times, waited past the 60 s file, then sent SIGSEGV.

- **Medieval Madness:** all 21 coils that fired equal the shim (148 fires), and all 24 switches equal it (122
  edges), on and off. 0 differences.
- **Cactus Canyon:** all 24 coils that fired equal the shim (137 fires), and all 24 switches equal it (124
  edges). 0 differences.
- **Crash record:** `SIGSEGV, up 182 s, sent by another program`, with the last 16 switch edges; `crashes 1` in
  each. No record for the faults the rig fixed.

## Spooky Rick and Morty and Alice Cooper (landing 10)

The two P-ROC titles run our modes through `pad/padmodes_proc.py`, loaded as the game's board class. It now also
starts the shared procgame Health from American and Dutch Pinball: `padvm_proc.py` and `padvm_py.so` go into the
same `pad/` folder, and only their health part runs. It counts whether or not a mode is set up. The files go in
`pad/`, next to `padmodes.log`.

- **A hold sent again is one fire.** The game sends the same schedule to a coil that is already on. That is now
  one hold until the coil is let go (disable, a schedule of 0, or a pulse), as the board sees it. This also holds
  for American and Dutch Pinball.

### Proof (Rick and Morty 2022.09.02, hidden and muted, slot 1)

The rig's other instrument: the board stand-in's driver log, read every 2 s. Coined, started, tapped 10 switches,
waited past the 60 s file, then sent SIGSEGV to the game.

- **All 17 coils that fired equal the board** (57 pulses and holds). 0 differences. The board's own flipper rule
  fired 3 more, which are not counted, by design.
- **Switches:** every tap is one on and one off (slingRight 3, slingPop 3, both inlanes 2), plus coin, start
  and launch.
- **Crash record:** `SIGSEGV, up 145 s, sent by another program`, with the last 16 switch edges. Then the
  game's own handler (pygame's) aborted it, recorded as its own `SIGABRT`: "the game stopped itself on purpose".

## Spooky Looney Tunes (landing 11)

Looney Tunes' update carries only the game program, with no launch line to preload from. Our native code gets in
only as the Godot extension `padvm_gd.so`, which until now loaded only for a video mode. Now `pad_modes.gd` loads it
at start, whether or not a mode is set up, after naming its own log folder as the health folder (`/game/tmp`).

- **The game's own board calls, through us.** As it loads, the extension (`godot/padgdhealth.c`) points the game
  program's imports of `write`, `read` and `close` (its GOT slots) at counters. They read the Warden messages the
  way the Unity titles' `padgate.c` does (`ph_spk_out` / `ph_spk_in`), then call what the game would have called.
- **Crash records** come from the same `ph_init` as every other maker, set up before Godot's own handler runs.

### Proof (Looney Tunes 2025.10.08, hidden and muted)

The rig's other instrument: the rig's Warden board, its coil counts and its switch log. Coined, started,
plunged, tapped six switches four times each, waited past the 60 s file, then sent SIGSEGV.

- **All 22 coils that fired equal the board** (129 pulses, holds and rule fires), and **all 12 switches equal it**
  (62 edges), on and off. 0 differences.
- **Crash record:** `SIGSEGV, up 115 s, sent by another program`, with the last 16 switch edges; the game ended.
