# PAD-1787: the machine's flight recorder

Part 1 of the machine-troubleshooting set. Builds on PAD-1786 (the input trace and the replay).

## What it is

`pad-rec.so` (`pinball_decryptor/resources/remote/pad-rec.c`, built by `build_rec.sh`) is a small preload
that sits first in the game's `LD_PRELOAD` on a Spike 2 machine. It wraps `open`/`read`/`write`/`close` on
`/dev/ttymxc1`, the node bus. Each call goes straight through to libc first. After that, the bytes are
copied into a RAM ring (a lock-free copy, nothing that can block). A thread decodes the ring and writes
16-byte records to `/dump/pad_flight`. The file moves to `.1` when it passes its cap, so the two files hold
2 x 4 MB at most.

It needs no library (`-nostdlib`). Every libc call resolves from the game, the same way PAD's mode runtime
does it. The decoder is tested under qemu by `t_rec.c` (23 checks, `build_rec.sh`).

### Records (format 1)

`u32 ms, u8 kind, u8 node, u16 id, u32 a, u32 b`, little endian. `core/flight_record.py` reads them.

- Session header (magic `PADR`, format, unix start time). Text parts: recorder version, game program path.
- Switch edges per board and bit. A snapshot of each board's switches at its first scan.
- Every coil command: fire (power and times), fire by rule, off. Nothing is held back or merged.
- Lamp, LED and other output frames: state changes only, at most one per 100 ms per frame kind. The latest
  one is always written.
- Board faults: no answer, short answer, bad checksum, error status, retry, answered again, and lost frames.
  Lost frames are decoded from the `0xff` status poll's word B, using the game's own `0x8010211f` check
  (hwshim PAD-249). Eight of each kind per board per minute go in one by one; past that they are counted.
- Marks from PAD's mode runtime (`pad_rec_event`): game start, each ball's end and game over, each with the
  four scores. Ball end and game over also ask for a flush.
- Its own cost: lost bytes, dropped records, CPU in the copy and in the thread, bytes and writes to the card.

Names are never looked up on the machine. `flight_record.names(tables_dir)` maps (board, bit) and
(board, coil) to names from the title's `switch_list.txt` and `coilmap.for_game`.

The `0xff` status poll's bytes 0..3 count the frames the board received, so they change on every poll. They
are not voltages. The bus has no voltage reading that we know of, so none is recorded. Tech alerts come from
the game, not the bus. They are left for the runtime marks in a later part.

## Where it is installed

The file goes to `/usr/local/bin/pad-rec.so`. Every PAD start-up block in `game_monitor` (`modehook.py`,
`remote_buttons.py`) now starts with
`[ -f /usr/local/bin/pad-rec.so ] && PADPRE=/usr/local/bin/pad-rec.so${PADPRE:+:$PADPRE}`. The block forms
from before this ticket are still recognised and stripped (`LEGACY`).

- **Remote access on** (`ssh_card._apply_ssh` -> `remote_buttons.sync_recorder_rootfs`). This covers a card
  with remote access and none of our modes.
- **A mode write** (`mode_install.py --rec`, passed by `mode_write.install_command`).
- **Remote buttons**, on a built card and live over the network (`prepare_rootfs`, `network_apply`).

The recorder stays on a card while any of those is there (`rec_owners`). Remote access off with no modes
and no buttons takes it away again.

On by default: no row. The measured cost is below.

## Proof (rig 1, Godzilla LE 1.16, two runs of about 193 s of game each)

Second run, with the status poll decoded:

- Coils: 5 coils, 16 recorded fires, the same 16 in hwshim's coil counters (the coilwatch numbers).
  No mismatch. The first run gave 18 = 18.
- Switches: exactly 2 edges per press. 10 for each flipper button (5 presses), 6 for each of 4 lanes
  (3 presses). The final levels match padsw's merged array (active-low on the bus).
- Faults: none. Lost bytes: 0. Dropped records: 0.
- Cost: 5.42 MB of bus traffic copied in 0.44 s of CPU (0.23% of a core, under qemu). The thread used
  0.49 s (0.25%). 27.5 KB written in 3 writes, about 8.5 KB a minute, so 2 x 4 MB holds about 16 hours of
  play.
- Before the status poll was decoded, the same run wrote 83 KB, 1906 of the 3048 records being board answers.
  Now there are 30.
- Latency: the game's write and read return libc's own result before any copy. The copy is a `memcpy` into
  the ring.

## Crash records, starts and hangs (moved from the mode runtime)

PAD-1788's crash handler, hang watchdog and start log now live in `pad-rec.so`, so every card with remote
access keeps `/dump/pad_crashes`, not only cards with PAD's modes. When the mode runtime is there, it hands over
the game's version, the running mode and mode.log's last lines (`pad_rec_crash_feed`). It also gives the 60 Hz
heartbeat (`pad_rec_tick`). Without the runtime, the heartbeat is the game writing to its boards. A crash puts a
crash mark in the flight record and writes it out, so the record runs right up to the crash. Hangs get a hang mark
and a hang-over mark. A v1.694.3 mode library, which kept the records itself, is left to do so.

Rig proof (Godzilla LE 1.16, hidden and muted):

- An 8 s hang in a mode tick was recorded and put on PAD's mode library, the crash_test mode and the tick thread.
- A null write in a mode was recorded as a SIGSEGV in PAD's mode library, while the crash_test mode ran.
- On a card with no modes, `kill -SEGV` from outside was recorded as sent by another program while the game was in
  its own code. starts.log says start 2 was a restart after crash 1.
- The flight record holds game start, hang, hang over and crash marks, in order.

## Marks from the runtime

The runtime marks the start and stop of each of PAD's modes (base or layer, with its priority) and a refused start
(once a mode). It also marks each tilt, each ball's start and the player up. The mode's name goes just before its
mark, and the reader puts it on that mark. Rig proof: mode start, refused, mode stop, layer start and stop, tilt,
ball end and the next ball start, all in order. A slam tilt is not an event on the game's bus, but the recorder
has the slam switch itself. Tech alerts are not seen by the runtime.

## Mode removal

Removing the modes from a card that also has remote access or the remote buttons keeps the start-up block, so
the recorder still loads. Each line in it is guarded by its file.

## Replay from the record (PAD-1813)

The Emulate tab's replay now reads the games from the flight record too, so a game still replays when the text
trace has rotated out. When both hold the same game, the record's copy is used.

- At a game's start the runtime sends a switch map: for each switch the game knows, its board, its bit, the game's
  switch id and its polarity (SWMAP). It also sends every switch closed at that moment (SWID), because the CPU
  board's own switches (coin door, service buttons) are on no bus.
- `flight_record.trace_text` turns a session into the text trace's lines: the game's start, the closed set, every
  mapped edge from 15 s before the start, the ball ends and the game over, on mode.log's clock (the marks carry
  mode.log's ms in `b`). A switch is closed when its level equals polarity bit 4, the rule the trace uses.
- Older builds whose switch records are 44 bytes get no map; their games still come from the text trace.
- PAD-1808's NVRAM-chip hooks took the next `read`/`open` with `dlsym(RTLD_NEXT)` from pad_mode.so, which skips
  pad-rec.so (loaded earlier). With PAD's modes on, the recorder saw no bus and wrote nothing. `chip_next_def` now
  takes the definition from the libraries between the program and the runtime, so pad-rec.so sits in the chain.
- Proven on the rig: Godzilla LE 1.16 and Iron Maiden LE 1.18, the record's game matches the runtime's own trace
  edge for edge (78 and 80 edges), with the same closed set, ball ends and game over.

## Left for later

- Tech alert marks: the runtime does not see tech alerts.
